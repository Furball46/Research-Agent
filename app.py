"""
AI Research & Content Agent
===========================

What this program does (the "agent loop"):

  1. PLAN      - The AI breaks your topic into a few smart search queries.
  2. RESEARCH  - The agent searches several free sources (news, web, Google News,
                 Wikipedia) and reads the actual articles.
  3. ANALYZE   - The AI compares the sources: where they agree, where they
                 disagree, key trends, and a simple explanation.
  4. REFLECT   - The AI decides: "Do I have enough info?" If NOT, it writes new
                 search queries and goes back to step 2 (up to MAX_ROUNDS times).
  5. PUBLISH   - The AI writes the final content (X thread, LinkedIn post, blog,
                 or newsletter) tailored to the audience you picked.

Run it with:   streamlit run app.py
"""

import json
import re
import time
from urllib.parse import urlparse, quote

import feedparser                  # reads RSS feeds (Google News)
import requests                    # downloads web pages
import streamlit as st             # builds the website
from bs4 import BeautifulSoup      # pulls readable text out of web pages
from ddgs import DDGS              # free DuckDuckGo search (no key needed)
from google import genai           # Google Gemini AI
from google.genai import types

# ---------------------------------------------------------------------------
# SETTINGS - feel free to change these
# ---------------------------------------------------------------------------
MAX_ROUNDS = 2              # how many times the agent may go back for more research
RESULTS_PER_QUERY = 4       # search results to keep per query, per search engine
MAX_ARTICLES_TO_READ = 8    # how many full articles to download and read
MAX_CHARS_PER_ARTICLE = 2500
# Free-tier Gemini models. The first one is the default. If a name stops working,
# the app automatically finds another model your key can use.
MODEL_CHOICES = ["gemini-3.5-flash", "gemini-2.5-flash"]

FORMATS = {
    "X / Twitter thread": (
        "Write a thread of 6-9 tweets. Number them like 1/, 2/ ... Each tweet MUST be "
        "under 280 characters. Tweet 1 is a strong hook. Last tweet is a takeaway."
    ),
    "LinkedIn post": (
        "Write a LinkedIn post of 180-300 words. Strong first line, short paragraphs, "
        "3-5 bullet insights, end with a question to drive comments, then 3-5 hashtags."
    ),
    "Blog article": (
        "Write a blog article of 600-900 words in Markdown. Include a catchy title, "
        "an intro, 3-5 sections with ## headings, a 'Key takeaways' bullet list, and "
        "a 'Sources' section listing the sources you cited by number."
    ),
    "Email newsletter": (
        "Write an email newsletter. Start with 'Subject:' and 'Preview text:' lines. "
        "Then a friendly greeting, a 'Top story' section, 'What's trending' bullets, "
        "a 'Why it matters to you' section, and a short sign-off."
    ),
}

AUDIENCES = {
    "Beginners": (
        "The reader knows nothing about this topic. Avoid jargon; if you must use a "
        "term, explain it in plain words. Use a simple analogy at least once."
    ),
    "Students": (
        "The reader is a college student. Be engaging and clear, connect the topic to "
        "school, careers, or everyday life, and include one 'what you can do' tip."
    ),
    "Professionals": (
        "The reader is a busy professional. Be concise and data-driven, lead with the "
        "business impact, and use industry vocabulary where it fits."
    ),
}


# ---------------------------------------------------------------------------
# AI HELPER - every call to Gemini goes through here
# ---------------------------------------------------------------------------
def ask_ai(client, model, prompt, want_json=False):
    """Send a prompt to Gemini. Retries if we hit the free-tier rate limit."""
    config = None
    if want_json:
        config = types.GenerateContentConfig(response_mime_type="application/json")

    for attempt in range(4):  # LOOP: try up to 4 times
        try:
            response = client.models.generate_content(
                model=model, contents=prompt, config=config
            )
            text = response.text or ""
            if want_json:
                return parse_json(text)
            return text
        except Exception as error:
            message = str(error)
            # IF the error is a rate limit (free tier), wait and try again
            if "429" in message or "RESOURCE_EXHAUSTED" in message:
                wait = 15 * (attempt + 1)
                st.toast(f"Free-tier rate limit hit, waiting {wait}s and retrying...")
                time.sleep(wait)
            else:
                raise  # any other error: stop and show it
    raise RuntimeError("Gemini kept rate-limiting us. Wait a minute and try again.")


def find_working_model(client, preferred, log):
    """Check the chosen model exists. IF not, ask Google which models this key
    can use and pick the best 'flash' one automatically."""
    try:
        client.models.generate_content(model=preferred, contents="Say OK")
        return preferred
    except Exception as error:
        if "404" not in str(error) and "NOT_FOUND" not in str(error):
            raise                      # a different problem (bad key, etc.)
    log.write(f"⚠️ Model `{preferred}` isn't available. Looking for one that is...")

    candidates = []
    for m in client.models.list():     # LOOP over every model Google offers
        name = m.name.replace("models/", "")
        actions = getattr(m, "supported_actions", None) or []
        if "generateContent" not in actions:
            continue
        skip_words = ["image", "tts", "audio", "live", "embedding", "vision", "robotics"]
        if "flash" in name and not any(w in name for w in skip_words):
            candidates.append(name)

    if not candidates:
        raise RuntimeError("Couldn't find a usable Gemini model for this API key.")
    # Prefer stable models over 'preview'/'exp' ones, and newest versions first
    stable = [c for c in candidates if "preview" not in c and "exp" not in c]
    pool = stable if stable else candidates
    pool.sort(reverse=True)            # higher version numbers sort first
    no_lite = [c for c in pool if "lite" not in c]
    chosen = (no_lite or pool)[0]
    log.write(f"✅ Using model `{chosen}` instead.")
    return chosen


def parse_json(text):
    """Turn the AI's reply into a Python dict, even if it added extra text."""
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if match:
            return json.loads(match.group(0))
        raise


# ---------------------------------------------------------------------------
# STEP 1: PLAN
# ---------------------------------------------------------------------------
def plan_searches(client, model, topic):
    prompt = f"""You are a research planner. The user wants to research: "{topic}".
Break it into 3 or 4 different search queries that together cover:
the latest news, the main debate or different viewpoints, and key data or trends.
Reply ONLY with JSON like: {{"queries": ["query one", "query two", "query three"]}}"""
    result = ask_ai(client, model, prompt, want_json=True)
    queries = result.get("queries", [])
    if not queries:            # IF the AI gave nothing back, fall back to the topic
        queries = [topic]
    return queries[:4]


# ---------------------------------------------------------------------------
# STEP 2: RESEARCH (the "tools" the agent can use)
# ---------------------------------------------------------------------------
def search_news(query):
    """Recent news articles from DuckDuckGo News."""
    found = []
    try:
        for r in DDGS().news(query, max_results=RESULTS_PER_QUERY):
            found.append({
                "title": r.get("title", ""),
                "url": r.get("url", ""),
                "snippet": r.get("body", ""),
                "date": r.get("date", ""),
                "kind": "News",
            })
    except Exception as error:
        st.write(f"⚠️ News search failed for '{query}': {error}")
    return found


def search_web(query):
    """General web pages (guides, explainers, reports) from DuckDuckGo."""
    found = []
    try:
        for r in DDGS().text(query, max_results=RESULTS_PER_QUERY):
            found.append({
                "title": r.get("title", ""),
                "url": r.get("href", ""),
                "snippet": r.get("body", ""),
                "date": "",
                "kind": "Web",
            })
    except Exception as error:
        st.write(f"⚠️ Web search failed for '{query}': {error}")
    return found


def search_google_news(query):
    """Headlines from the Google News RSS feed (a second, independent news source)."""
    found = []
    try:
        feed = feedparser.parse(
            f"https://news.google.com/rss/search?q={quote(query)}&hl=en-US&gl=US&ceid=US:en"
        )
        for entry in feed.entries[:RESULTS_PER_QUERY]:
            snippet = BeautifulSoup(entry.get("summary", ""), "html.parser").get_text()
            found.append({
                "title": entry.get("title", ""),
                "url": entry.get("link", ""),
                "snippet": snippet,
                "date": entry.get("published", ""),
                "kind": "Google News",
            })
    except Exception as error:
        st.write(f"⚠️ Google News failed for '{query}': {error}")
    return found


def get_wikipedia_background(topic):
    """A short encyclopedia summary for background context."""
    try:
        search = requests.get(
            "https://en.wikipedia.org/w/api.php",
            params={"action": "opensearch", "search": topic, "limit": 1, "format": "json"},
            headers={"User-Agent": "StudentResearchAgent/1.0"},
            timeout=10,
        ).json()
        if not search[1]:      # IF Wikipedia has no page for this topic
            return None
        title = search[1][0]
        summary = requests.get(
            f"https://en.wikipedia.org/api/rest_v1/page/summary/{quote(title)}",
            headers={"User-Agent": "StudentResearchAgent/1.0"},
            timeout=10,
        ).json()
        return {
            "title": f"Wikipedia: {title}",
            "url": summary.get("content_urls", {}).get("desktop", {}).get("page", ""),
            "snippet": summary.get("extract", ""),
            "date": "",
            "kind": "Encyclopedia",
            "full_text": summary.get("extract", ""),
        }
    except Exception:
        return None


def read_article(url):
    """Download a web page and keep only the readable paragraph text."""
    try:
        page = requests.get(url, timeout=10, headers={"User-Agent": "Mozilla/5.0"})
        if page.status_code != 200:
            return ""
        soup = BeautifulSoup(page.text, "html.parser")
        paragraphs = []
        for p in soup.find_all("p"):           # LOOP over every <p> on the page
            text = p.get_text(" ", strip=True)
            if len(text) > 60:                 # IF it's a real sentence, not a menu item
                paragraphs.append(text)
        return " ".join(paragraphs)[:MAX_CHARS_PER_ARTICLE]
    except Exception:
        return ""


def research(queries, sources, seen_urls, log):
    """Run every query through every search tool, skipping duplicates."""
    tools = [search_news, search_google_news, search_web]
    for query in queries:                      # LOOP over queries
        log.write(f"🔎 Searching: **{query}**")
        for tool in tools:                     # LOOP over search tools
            for item in tool(query):           # LOOP over results
                if not item["url"] or item["url"] in seen_urls:
                    continue                   # skip blanks and duplicates
                seen_urls.add(item["url"])
                sources.append(item)

    # Read the full text of the articles we haven't read yet
    read_count = sum(1 for s in sources if s.get("full_text"))
    for source in sources:
        if read_count >= MAX_ARTICLES_TO_READ:
            break
        if "full_text" in source:              # already read (or tried) this one
            continue
        if "news.google.com" in source["url"]: # Google redirect links can't be read directly
            source["full_text"] = ""
            continue
        log.write(f"📖 Reading: {source['title'][:80]}")
        source["full_text"] = read_article(source["url"])
        if source["full_text"]:
            read_count += 1
    return sources


# ---------------------------------------------------------------------------
# STEP 3 + 4: ANALYZE and REFLECT
# ---------------------------------------------------------------------------
def build_source_text(sources):
    """Number each source so the AI can cite them like [1], [2]."""
    blocks = []
    for number, s in enumerate(sources, start=1):
        body = s.get("full_text") or s["snippet"]
        domain = urlparse(s["url"]).netloc.replace("www.", "")
        blocks.append(
            f"[{number}] ({s['kind']}, {domain}, {s['date']}) {s['title']}\n{body}"
        )
    return "\n\n".join(blocks)


def analyze(client, model, topic, sources):
    prompt = f"""You are a careful research analyst. Topic: "{topic}".
Below are numbered sources. Analyze them - do NOT just summarize.

{build_source_text(sources)}

Reply ONLY with JSON in exactly this shape:
{{
  "key_insights": ["insight with citation like [2][5]", ...],   (4-6 items)
  "trends": ["a pattern or direction you notice across sources [n]", ...],
  "where_sources_agree": ["...", ...],
  "where_sources_disagree": ["what differs and which sources say what [n] vs [m]", ...],
  "simple_explanation": "explain the core idea in 2-3 sentences a 12-year-old would get",
  "source_quality_notes": "which sources seem most/least reliable and why",
  "enough_information": true or false,
  "missing_info": "what important angle is still missing (empty if none)",
  "follow_up_queries": ["new search to fill the gap", ...]   (empty if enough_information is true)
}}"""
    return ask_ai(client, model, prompt, want_json=True)


# ---------------------------------------------------------------------------
# STEP 5: PUBLISH
# ---------------------------------------------------------------------------
def write_content(client, model, topic, analysis, sources, fmt, audience):
    source_list = "\n".join(
        f"[{i}] {s['title']} - {s['url']}" for i, s in enumerate(sources, start=1)
    )
    prompt = f"""You are an expert content writer. Using ONLY the research below,
write about "{topic}".

FORMAT: {fmt}. {FORMATS[fmt]}
AUDIENCE: {audience}. {AUDIENCES[audience]}

Rules:
- Base every claim on the research. Do not invent facts or numbers.
- Mention at least one point where sources disagree, if there is one.
- Add your own short commentary on why this matters for this audience.

RESEARCH ANALYSIS (JSON):
{json.dumps(analysis, indent=2)}

SOURCES:
{source_list}
"""
    return ask_ai(client, model, prompt)


# ---------------------------------------------------------------------------
# THE WEBSITE
# ---------------------------------------------------------------------------
st.set_page_config(page_title="AI Research Agent", page_icon="🤖", layout="wide")
st.title("🤖 AI Research & Content Agent")
st.caption(
    "Type any topic. The agent researches multiple sources, compares them, "
    "spots trends, and writes content for the audience you choose."
)

with st.sidebar:
    st.header("⚙️ Settings")
    # Use the key from secrets if it exists, otherwise let the user paste one
    try:
        default_key = st.secrets.get("GEMINI_API_KEY", "")
    except Exception:          # no secrets file yet - that's fine
        default_key = ""
    api_key = st.text_input(
        "Gemini API key", value=default_key, type="password",
        help="Free at https://aistudio.google.com/app/apikey",
    )
    model = st.selectbox("Model", MODEL_CHOICES)
    st.markdown("---")
    st.markdown(
        "**How it works**\n\n1. Plan searches\n2. Research many sources\n"
        "3. Compare & analyze\n4. Reflect: need more? → loop back\n5. Write content"
    )

topic = st.text_input("What topic should I research?",
                      placeholder="e.g. AI in healthcare, NBA trade rumors, study tips for finals")
col1, col2 = st.columns(2)
with col1:
    fmt = st.selectbox("Output format", list(FORMATS.keys()))
with col2:
    audience = st.selectbox("Audience", list(AUDIENCES.keys()))

run = st.button("🚀 Run the agent", type="primary")

if run:
    # IF/ELSE checks before we start
    if not api_key:
        st.error("Please paste your free Gemini API key in the sidebar first.")
    elif not topic.strip():
        st.error("Please type a topic to research.")
    else:
        client = genai.Client(api_key=api_key)
        sources, seen_urls = [], set()
        analysis = None

        try:
            with st.status("Agent is working...", expanded=True) as log:
                # STEP 0: make sure the AI model name works
                model = find_working_model(client, model, log)

                # STEP 1: PLAN
                log.write("🧠 **Planning** the research...")
                queries = plan_searches(client, model, topic)
                log.write("Plan: " + " · ".join(f"`{q}`" for q in queries))

                wiki = get_wikipedia_background(topic)
                if wiki:
                    sources.append(wiki)
                    seen_urls.add(wiki["url"])
                    log.write("📚 Got background from Wikipedia")

                # STEPS 2-4: RESEARCH → ANALYZE → REFLECT, repeated as needed
                for round_number in range(1, MAX_ROUNDS + 1):
                    log.write(f"--- **Research round {round_number}** ---")
                    sources = research(queries, sources, seen_urls, log)

                    if len(sources) == 0:
                        raise RuntimeError("No sources found. Try a different topic.")

                    log.write(f"🧪 **Analyzing** {len(sources)} sources...")
                    analysis = analyze(client, model, topic, sources)

                    # REFLECT: does the agent think it has enough?
                    if analysis.get("enough_information", True):
                        log.write("✅ Agent decided it has enough information.")
                        break
                    elif round_number == MAX_ROUNDS:
                        log.write("⏱️ Reached the research limit; moving on.")
                    else:
                        log.write(f"🔁 Gap found: *{analysis.get('missing_info', '')}*")
                        queries = analysis.get("follow_up_queries", [])[:3]
                        if not queries:
                            break

                # STEP 5: PUBLISH
                log.write(f"✍️ **Writing** a {fmt} for {audience.lower()}...")
                content = write_content(client, model, topic, analysis, sources, fmt, audience)
                log.update(label="Done!", state="complete", expanded=False)

            # ---------- Show the results ----------
            tab1, tab2, tab3 = st.tabs(["📝 Content", "🔬 Analysis", "🔗 Sources"])

            with tab1:
                st.markdown(content)
                st.download_button("⬇️ Download as text", content,
                                   file_name=f"{topic[:40].replace(' ', '_')}.md")

            with tab2:
                st.subheader("In simple terms")
                st.info(analysis.get("simple_explanation", ""))
                sections = [
                    ("💡 Key insights", "key_insights"),
                    ("📈 Trends", "trends"),
                    ("🤝 Where sources agree", "where_sources_agree"),
                    ("⚖️ Where sources disagree", "where_sources_disagree"),
                ]
                for heading, key in sections:
                    st.subheader(heading)
                    items = analysis.get(key, [])
                    if items:
                        for item in items:
                            st.markdown(f"- {item}")
                    else:
                        st.write("Nothing notable.")
                st.subheader("🧐 Source quality")
                st.write(analysis.get("source_quality_notes", ""))

            with tab3:
                kinds = {}
                for s in sources:
                    kinds[s["kind"]] = kinds.get(s["kind"], 0) + 1
                st.write(f"**{len(sources)} sources** — " +
                         ", ".join(f"{n} {k}" for k, n in kinds.items()))
                for number, s in enumerate(sources, start=1):
                    read = "✅ read in full" if s.get("full_text") else "snippet only"
                    st.markdown(f"**[{number}]** [{s['title']}]({s['url']}) "
                                f"— *{s['kind']}*, {read}")

        except Exception as error:
            st.error(f"Something went wrong: {error}")
            if "API key" in str(error) or "API_KEY" in str(error):
                st.info("Double-check your Gemini API key in the sidebar.")
            elif "not found" in str(error).lower():
                st.info("That model name may have changed — pick another in the sidebar.")
