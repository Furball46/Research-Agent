# 🤖 AI Research & Content Agent

A website where you type **any topic**, and an AI agent:

1. **Plans** a set of search queries
2. **Researches** several sources: DuckDuckGo News, Google News, general web pages and Wikipedia, and reads the full articles
3. **Analyzes** them: key insights, trends, where sources agree and disagree, source quality, and a plain-English explanation
4. **Reflects** on whether it has enough information. If not, it writes new searches and loops back to step 2
5. **Publishes** an X thread, LinkedIn post, blog article or email newsletter written for **beginners, students or professionals**

Everything is free. The AI is Google Gemini (free tier) and the search tools need no keys.

---

## Part 1: Run it on your computer (about 10 minutes)

### Step 1: Install Python
- Download Python 3.10 or newer from https://www.python.org/downloads/
- **Windows:** on the first installer screen, tick **"Add Python to PATH"**.
- To check it worked, open a terminal (Windows: search "Command Prompt"; Mac: "Terminal") and type:
  ```
  python --version
  ```
  (On a Mac, use `python3` if `python` doesn't work.)

### Step 2: Get your free Gemini API key
1. Go to https://aistudio.google.com/app/apikey and sign in with a Google account.
2. Click **Create API key** and copy it.
3. Keep it private, like a password. Don't paste it into your code or post it online.

### Step 3: Put the project files in a folder
Make a folder called `research-agent` and put `app.py` and `requirements.txt` inside it.

### Step 4: Install the libraries
In the terminal, go to the folder and install:
```
cd path/to/research-agent
pip install -r requirements.txt
```
(Mac: use `pip3` if `pip` doesn't work.)

### Step 5: Start the website
```
streamlit run app.py
```
Your browser opens at http://localhost:8501. Paste your API key in the left sidebar, type a topic, pick a format and audience, and click **Run the agent**.

To stop it, press `Ctrl + C` in the terminal.

---

## Part 2: Put it online for free (optional, but great for your submission)

Streamlit Community Cloud gives you a public link you can send your professor.

1. Create a free account at https://github.com, then a **new repository**. Upload `app.py` and `requirements.txt`. **Do not upload your API key.**
2. Go to https://share.streamlit.io, sign in with GitHub, click **Create app**, and pick your repository with `app.py` as the main file.
3. Before deploying, open **Advanced settings → Secrets** and paste:
   ```
   GEMINI_API_KEY = "your-key-here"
   ```
   The app reads the key from there, so visitors won't need their own.
4. Click **Deploy**. In a minute or two you'll get a link like `https://your-app.streamlit.app`.

---

## Troubleshooting

| Problem | Fix |
|---|---|
| `'streamlit' is not recognized` | Try `python -m streamlit run app.py` |
| "rate limit" / 429 message | The free tier allows a limited number of requests per minute. The app waits and retries; if it keeps happening, wait a minute. |
| "model not found" | Google renamed a model. Choose another model in the sidebar dropdown. |
| Search finds nothing | DuckDuckGo sometimes throttles. Wait a minute or try a broader topic. |
| API key error | Copy the key again from AI Studio with no extra spaces. |

---

## Where the if/else statements and loops are (for the rubric)

- **Loops:** the main research → analyze → reflect loop (`for round_number in range(...)`), looping over queries and search tools in `research()`, the retry loop in `ask_ai()`, the paragraph loop in `read_article()`, and the loops that display results.
- **If/else:** checking for an API key and topic before running, the agent's decision to stop or keep researching (`if analysis.get("enough_information")... elif... else`), skipping duplicate URLs, handling rate-limit errors versus other errors, and filtering out short menu text when reading articles.

## Ideas to make it even better
- Add a "Stocks" mode that pulls real prices with the `yfinance` library and charts them
- Save past reports and compare how a topic changes week to week
- Let the user paste their own PDF or notes as an extra source
- Add a fact-check pass where a second AI call checks every claim against the sources
