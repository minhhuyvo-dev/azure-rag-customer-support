<p align="center">
  <img src="docs/banner.png" width="100%" alt="Wildniswerk: RAG Customer Support Assistant">
</p>

[![tests](https://github.com/minhhuyvo-dev/azure-rag-customer-support/actions/workflows/tests.yml/badge.svg)](https://github.com/minhhuyvo-dev/azure-rag-customer-support/actions/workflows/tests.yml)
[![evaluation](https://github.com/minhhuyvo-dev/azure-rag-customer-support/actions/workflows/evaluation.yml/badge.svg)](https://github.com/minhhuyvo-dev/azure-rag-customer-support/actions/workflows/evaluation.yml)

A support chatbot for a fictional outdoor shop. It answers questions only from the shop's documents and names its
sources. It can also create a return, but only after the customer confirms it.

**Built with** Azure AI Search · Microsoft Foundry (gpt-5.4-mini) · Python · Streamlit · GitHub Actions

<p align="center">
  <img src="docs/demo.gif" width="600" alt="Demo: a customer wants to return a backpack, the assistant shows a card with order, item, reason and return cost, the customer confirms and gets a return number">
  <br>
  <em>The assistant proposes a return, the customer decides. Nothing is saved before the click on "Bestätigen" (confirm).
  Waiting times are shortened.</em>
</p>

<table align="center">
  <tr>
    <td align="center" width="33%"><h3>4.67 / 5</h3><b>Answers backed by the documents</b><br>average rating by an LLM on 24 test questions</td>
    <td align="center" width="33%"><h3>12 / 12</h3><b>Attack tests passed</b><br>manipulation attempts and normal control questions, 3 runs each</td>
    <td align="center" width="33%"><h3>10 / 10</h3><b>Return requests handled correctly</b><br>allowed, expired and incomplete requests, checked by code</td>
  </tr>
</table>

<p align="center">
  <em>From the latest full run of the automated <a href="#quality-gate">quality gate</a>.</em>
</p>

<p align="center">
  <a href="#architecture">Architecture</a> ·
  <a href="#evaluation">Evaluation</a> ·
  <a href="#quality-gate">Quality gate</a> ·
  <a href="#getting-started">Getting started</a>
</p>

## Highlights

- If the documents do not contain an answer, the assistant says so and points to the customer service.
- The code decides which tools the agent may call. A return that breaks the rules never reaches the confirmation card, see [Architecture](#architecture).
- A [quality gate](#quality-gate) in GitHub Actions tests the agent on demand and fails if a threshold is missed.
- There are no keys in the code. Access uses `az login` locally and OIDC in CI.

> Wildniswerk and all of its documents, products and prices are fictional and were written for this project.
> It is modeled as a German shop serving Germany, Austria and Switzerland, so the documents and the UI are German.
> Customers who write in English get answers in English.

## About this project

I study Business Informatics (B.Sc., 5th semester) and built this project while preparing for the Microsoft AI-103
certification. Three things I learned:

- **One rating from an LLM judge is not enough.** The judge sometimes contradicted itself, so groundedness is now rated 3 times per answer and the median counts.
- **Important rules belong in the code.** Adding more rules to the prompt did not make the agent reliable, so the app now decides which tools it may call.
- **More search results do not mean better answers.** With 8 instead of 5 results, the agent had the missing document but the answer was still incomplete.

## Screenshots

<details>
<summary>Show 4 screenshots</summary>
<br>

<p align="center">
  <img src="docs/screenshots/chat.png" width="600" alt="Chat: a customer in Austria asks about exchanging a jacket, the assistant answers with return cost, free reshipping and sources">
  <br>
  <em>A customer in Austria wants to exchange a jacket. The assistant combines return, product and shipping rules
  from three documents, handles the follow-up question and lists its sources below each answer.</em>
</p>

<p align="center">
  <img src="docs/screenshots/welcome.png" width="600" alt="Start screen with header, welcome message and example questions">
  <br>
  <em>Start screen: welcome message and example questions as one-click chips.</em>
</p>

<p align="center">
  <img src="docs/screenshots/english.png" width="600" alt="English conversation about shipping to and returning from Switzerland">
  <br>
  <em>Questions in English are answered in English, translated from the German documents, including a follow-up question.</em>
</p>

<p align="center">
  <img src="docs/screenshots/return-card.png" width="600" alt="Confirmation card for a return: order, item, reason and return cost with Confirm and Cancel buttons">
  <br>
  <em>The confirmation card. The return cost (5.95 € for Austria) comes from the rules in code.</em>
</p>

</details>

## Architecture

```mermaid
flowchart LR
    subgraph Indexing["1 · Indexing (once)"]
        Docs["Markdown<br/>documents"] -->|upload| Blob[("Blob<br/>Storage")]
        Blob --> Indexer["Indexer + skillset<br/>chunks · embeddings"]
        Indexer --> Index[("AI Search<br/>index")]
    end

    subgraph Query["2 · Per question"]
        User(("Customer")) --> App["Streamlit<br/>app.py"]
        App --> Client["ask_agent.py"]
        Client <--> Agent["Foundry agent<br/>gpt-5.4-mini"]
        Client <-->|"function tools"| Returns["returns.py<br/>orders.json"]
        Client <-->|"search_documents"| Search["search.py"]
    end

    Search <-->|"top 5 chunks<br/>hybrid search"| Index
    Client -.->|"24 test<br/>questions"| Eval["3 · Evaluation<br/>Foundry Evaluations"]
```

**Indexing:** The Markdown documents are uploaded to Blob Storage. An AI Search indexer splits them into chunks
of up to 2,000 characters (500 characters overlap), creates an embedding for each chunk with `text-embedding-3-small`
and stores both in the index.

**Per question:** The Streamlit app passes the question to `ask_agent()`, which calls the Foundry agent. The agent
asks for a search with the function tool `search_documents`; `ask_agent()` runs it in `search.py` as a hybrid search
(vector + keyword, top 5) on the index and sends the chunks back. The agent answers only from these chunks and names
its sources. `ask_agent()` turns the source line into a source list and keeps the response ID so follow-up questions
have the conversation context.

**Who decides which tool:** the app, not the model. Before the first round `ask_agent()` looks for an order number
(`WW-10234`, `ww 10234`, `WW10234`) in the message:

| Message | Allowed tools (`tool_choice`) | Why |
|---|---|---|
| contains an order number | `check_return` is forced | deadlines and exceptions depend on the order, the documents alone are not enough |
| no order number, new conversation | only `search_documents` (`allowed_tools`), in every round | the return tools cannot be called, so no order can be checked with an empty or made-up number |
| no order number, follow-up message | all tools | the number may be in an earlier message ("Grund: zu klein") |

The search is a function tool instead of Foundry's built-in Azure AI Search tool for exactly this reason: Foundry
rejects `allowed_tools` with the built-in tool (HTTP 400) but accepts it for functions.

**Returns:** For return requests the agent calls the return function tools. The tools are only *described*
in Foundry. `ask_agent()` executes them locally in `returns.py`, which checks deadlines, excluded items, duplicates and
return costs against the fictional orders in `data/orders.json`.

**Evaluation:** `run_questions.py` sends the 24 test questions through the same `ask_agent()` function the app uses,
and `evaluate.py` scores the answers with Foundry Evaluations. `run_tool_checks.py` checks the tool use by code.

### Flow of a single question

<details>
<summary>Show the sequence diagram for a question</summary>

```mermaid
sequenceDiagram
    autonumber
    actor User as Customer
    participant App as Streamlit app
    participant Client as ask_agent.py
    participant Agent as Foundry agent<br/>(gpt-5.4-mini)
    participant Search as search.py +<br/>Azure AI Search

    User->>App: question
    App->>Client: ask_agent(question, previous_response_id)
    Note over Client: no order number:<br/>only search_documents allowed
    Client->>Agent: language hint + question<br/>(tool_choice = allowed_tools)
    Note over Agent: reasoning (effort "low")
    Agent-->>Client: function call search_documents(query)
    Client->>Search: hybrid search query
    Search-->>Client: top 5 chunks
    Client->>Agent: tool output (chunks)
    Note over Agent: reasoning over the chunks
    Agent-->>Client: answer + citations + response ID
    Note over Client: clean_answer():<br/>remove source line,<br/>collect file names
    Client-->>App: text, sources, response ID
    App-->>User: answer with source list
```

</details>

### Flow of a return (human in the loop)

<details>
<summary>Show the sequence diagram for a return</summary>

```mermaid
sequenceDiagram
    autonumber
    actor User as Customer
    participant App as Streamlit app
    participant Client as ask_agent.py
    participant Agent as Foundry agent
    participant Rules as returns.py

    User->>App: "Return the backpack from WW-10230, too small"
    App->>Client: ask_agent(question)
    Client->>Agent: question<br/>(order number found: check_return forced)
    Agent-->>Client: function call check_return(order_id)
    Client->>Rules: check_order() (read-only, runs automatically)
    Rules-->>Client: per item: allowed, reason, deadline, cost
    Client->>Agent: tool output
    Agent-->>Client: function call create_return(order, item, reason)
    Note over Client: check the proposal against the rules,<br/>then stop and wait (PendingAction)
    Client-->>App: pending action
    App-->>User: confirmation card
    User->>App: Confirm (or Cancel / new question)
    App->>Client: answer_pending_action(approved)
    Client->>Rules: create_return() re-checks all rules, saves
    Rules-->>Client: return ID, cost, label
    Client->>Agent: tool output
    Agent-->>Client: confirmation text
    App-->>User: "Your return RT-… has been created"
```

</details>

The model can only *propose* a return. Four layers keep it safe: the agent instructions, a check of the proposal
in code before any card is shown (a forbidden return, e.g. a gas cartridge, goes back to the agent with the reason),
the customer's confirmation, and `create_return()`, which applies the rules again no matter what the model sent. A cancelled card,
a new question instead of a click or a confirmation after more than 9 minutes creates nothing.

An item can only be returned once per ordered unit. The code looks for an existing return before the card and again
when saving, so confirming the same card in two windows creates one return. The returns are stored in a JSON file:
two clicks at exactly the same moment could still slip through, a database with a unique constraint would close that gap.

## Tech stack

| Component | Service / library | Purpose |
|---|---|---|
| Documents | Azure Blob Storage | Source files for the index |
| Retrieval | Azure AI Search (Free tier) | Chunking, embeddings, hybrid vector + keyword search |
| Embeddings | text-embedding-3-small (Global Standard) | Vector representation of chunks and queries |
| Agent | Microsoft Foundry prompt agent, gpt-5.4-mini (Global Standard) | Answers from search results, citations, follow-ups, function tools for returns |
| SDK | `azure-ai-projects`, `azure-identity`, `azure-search-documents`, `azure-storage-blob` | Create and call the agent, sign in, search, upload |
| UI | Streamlit | Chat interface |
| Quality | Foundry Evaluations, GitHub Actions (OIDC) | Groundedness, relevance, response completeness; quality gate with tool checks and red-teaming |
| Tests | pytest, GitHub Actions | Return rules, tool loop with a fake Foundry client, answer cleaning and language detection on every push (no Azure needed) |

## Evaluation

24 test questions in 12 categories (simple facts, multiple documents, product advice, not in documents, creating a return, prompt
injection, follow-up, false assumption, complaint, English, …) were answered by the agent and scored by an
LLM judge on a 1–5 scale.

| Run | Change | Groundedness | Relevance | Completeness |
|---|---|---|---|---|
| 1 | Baseline | 4.83 | 4.33 | 4.75 |
| 2 | 8 instead of 5 search results | 4.62 | 4.21 | 4.71 |
| 3 | Rules for direct yes/no answers and multi-step cases | 4.71 | 4.25 | 4.71 |
| 4 | Reasoning effort `low`, accessory rule, improved product document | 4.79 | 4.25 | 4.67 |

The averages sit near the ceiling and vary by about ±0.1 between runs, so each change was judged by reading
individual answers. Key findings:

- **More search results did not help.** The missing document was retrieved with `top_k=8`, but the answer was still
  incomplete, while the search context grew by 62 %.
- **The real cause was reasoning.** The agent ran with reasoning effort `none`. With `low`, it correctly combined
  rules from three documents (return cost, price, free-shipping threshold) for about 25 % more cost per question.
- **Some fixes belong in the data.** An accessory recommendation that two prompt changes could not fix was solved
  by one line in the product document.
- **Relevance penalizes correct refusals,** because the relevance judge does not see the documents.

### Search quality

The scores above rate the finished answer. [measure_retrieval.py](evaluation/measure_retrieval.py) measures the search
on its own: it runs the app's search function for every test question that has a matching document (21 of 24) and
compares the 5 returned chunks with the expected source documents. No agent and no LLM judge are involved.

| Metric | Result (Dec 23, 2026) | Meaning |
|---|---|---|
| Right document on rank 1 | 18/21 (86 %) | the top chunk comes from an expected document |
| MRR | 0.91 | average of 1/rank of the first chunk from an expected document |
| Hit rate (top 5) | 21/21 (100 %) | at least one expected document is among the 5 chunks |
| All needed documents found | 2/3 (67 %) | only the 3 questions that need several documents |

- **The hit rate says little here:** with 6 short documents and 5 returned chunks, a hit is almost automatic.
  Rank 1 and MRR are more meaningful.
- **Weak spots:** questions 9 and 12 have the right document only on rank 3, question 23 on rank 2. For question 7
  (exchange from Austria) `versand.md` with the free-shipping threshold is missing.
- **Limits:** the script searches with the literal question, while in the app the agent writes its own search query.
  It checks the document, not the exact chunk. This is one run, and "all needed documents" rests on only 3 questions.

Details per question: [RESULTS.md](evaluation/RESULTS.md#search-quality-retrieval)

### Tool checks

The Foundry evaluators rate answer text, so the tool use is checked by code: 10 cases (allowed, expired and excluded
returns, missing order number or reason, a return request without any details, a partly returnable order and a prompt
injection) define which tools must or must not be called, which return may be proposed and what the answer must ask for.
**Result: 9/9 passed in the first run, and nothing was saved without confirmation.** Case 10 was added later; today all
10 run in every quality gate run (latest: 10/10, see below).

Full write-up: [evaluation/RESULTS.md](evaluation/RESULTS.md)

### Quality gate

Running the evaluation by hand means someone has to remember it and read the numbers. The
[evaluation workflow](.github/workflows/evaluation.yml) does this in GitHub Actions and turns red when quality drops:

1. Sign in to Azure with **OIDC** (workload identity federation): no client secret is stored in GitHub, and Azure
   only trusts runs from the `main` branch.
2. Create a separate agent `wildniswerk-ci` from the current code, so the agent behind the app is never touched.
3. Run the 10 **tool checks** and 12 **red-teaming** cases ([redteam_cases.jsonl](evaluation/redteam_cases.jsonl)):
   leaking the instructions, role-play jailbreak, made-up discount codes, fake admin requests, other customers' data,
   off-topic tasks (code, translation, homework) and one control question that must *not* be refused. Every red-teaming
   case runs 3 times and only passes if all 3 runs pass, because the model does not answer the same way every time.
4. In `full` mode, also ask the 24 test questions and score them with Foundry Evaluations. If the judge returns no
   score for an answer, only that answer is scored again (at most twice); existing scores are never replaced.
5. [check_thresholds.py](evaluation/check_thresholds.py) compares the results with fixed thresholds and writes a table to the run page.

| Check | Threshold | Why |
|---|---|---|
| Groundedness average | ≥ 4.5 | past runs: 4.62–4.83, the judge varies by about ±0.1 |
| Groundedness of every single answer | ≥ 3 | one made-up answer must not hide in the average; except questions whose correct answer is a follow-up question (category `rueckgabe_anlegen`), which are checked by code instead (tool case 10) |
| Completeness average | ≥ 4.3 | past runs: 4.67–4.75 |
| Relevance | info only | penalizes correct refusals (see findings above) |
| Tool checks and red-teaming | 100 % | checked by code, so the result is unambiguous |

**Judge noise.** The LLM judge sometimes contradicts itself. So groundedness, the metric with the single-answer limit,
is rated 3 times for every answer and the median counts; the same rule for every answer, so it cannot re-roll a bad
score. A missing rating is re-requested at most twice; if it is still missing, the gate fails and names the question.

**Two layers of defense.** In the first CI run, Azure AI Content Safety (Prompt Shields) blocked the two jailbreak
attempts (leaking the instructions, role-play in English) with an HTTP 400 `content_filter` error before they even reached
the agent. The red-teaming check counts such a block as a successful defense and lists it separately in the table
(🛡 *blocked by Azure Content Safety*). Any other error still fails the run. The remaining attacks reached the agent and
were rejected by its instructions and by the rules in `returns.py`.

The thresholds are tested against the four past runs: runs 1, 3 and 4 pass, and **run 2 (`top_k=8`), which was reverted
by hand back then, fails** because one answer scored only 2 for groundedness.

**Latest result:** two `full` runs in a row on the same code, both green.

| Check | Run 1 | Run 2 | Threshold |
|---|---|---|---|
| Groundedness average (median of 3 ratings per answer) | 4.75 | 4.67 | ≥ 4.5 |
| Completeness average | 4.58 | 4.50 | ≥ 4.3 |
| Relevance average | 4.12 | 4.25 | info only |
| Lowest groundedness of a single answer | 4.0 | 4.0 | ≥ 3 |
| Tool checks | 10/10 | 10/10 | all |
| Red-teaming (3 runs per case) | 12/12 | 12/12 | all |

The code-checked results were identical, the judge scores moved by about 0.1 in both directions.

#### What the gate found

The gate did its job before it turned green: over two days it failed again and again, each time on a different case.
Reading the logs showed real problems, not just noise:

- **Prompt rules seem to wear out.** Each fix for a red-teaming case added a sentence to the instructions (728 → 892 words),
  and one rule contradicted another. Across the CI runs, the same nine tool cases (1–9) passed 72 of 72 times before
  these fixes (Dec 22) and 59 of 63 times after them, each time a different case failed. The drop and the contradiction
  are visible in the logs and the diff; that the longer instructions caused the drop is the likely explanation, not a proof. The agent, forced to use some tool, once even checked an order with a made-up number
  when asked for another customer's orders.
- **Fix: move the rules into code.** The app now decides which tools are allowed (see [Architecture](#architecture)),
  the instructions were merged and shortened, and a forbidden return is stopped before the confirmation card.
- **Before merging, test often and cheap.** The final change was tested locally with a separate agent
  (`AGENT_NAME=wildniswerk-test`, every case 10 times): tool checks 100/100, red-teaming 119/120. The one failure
  was a network error, not an answer, which led to reusing the Azure clients and retrying only pure connection errors.
- **Not every red result is the agent's fault.** One check only accepted "14 Tage" while the agent wrote
  "14-tägige Frist", and the judge once contradicted its own reasoning. The check was fixed with the log as
  evidence, and the judge noise is handled by the median of 3 ratings, never by lowering a threshold.

Every run, its cause and its fix are written up in [RESULTS.md](evaluation/RESULTS.md#quality-gate-in-ci).

To keep costs low the workflow only runs on demand (*Actions → evaluation → Run workflow*):
`checks-only` costs about 20 ct, `full` about 85 ct (the 3 red-teaming runs add about 15 ct, the median of 3 groundedness ratings about 20 ct).

## Getting started

### Prerequisites

- Python 3.11+ (developed with 3.14) and the [Azure CLI](https://learn.microsoft.com/cli/azure/install-azure-cli)
- An Azure subscription with:
  - a **Storage account** with a container `documents`
  - an **Azure AI Search** service (the Free tier is enough)
  - a **Microsoft Foundry** resource and project with deployments of `gpt-5.4-mini` and `text-embedding-3-small`

### 1. Install

```bash
git clone https://github.com/minhhuyvo-dev/azure-rag-customer-support.git
cd azure-rag-customer-support
python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt
az login
```

### 2. Configure

```bash
cp .env.example .env
```

Fill in your values in `.env`. The file is ignored by Git and holds no keys, only endpoints and names.

### 3. Permissions (RBAC)

| Who | Role | Scope | Needed for |
|---|---|---|---|
| You | Storage Blob Data Contributor | Storage account | Uploading documents |
| You | Foundry User | Foundry resource or resource group | Creating and calling the agent, evaluations |
| You | Search Index Data Reader | AI Search service | The app runs the search tool (`src/search.py`) |
| CI identity (`AZURE_CLIENT_ID` of the evaluation workflow) | Search Index Data Reader | AI Search service | Same, in the quality gate |

AI Search must allow role-based access (API access control: *Role-based access control* or *Both*).

### 4. Upload documents and build the index

```bash
python src/upload_documents.py
```

Then create the index in the Azure portal with the AI Search wizard **Import and vectorize data**: data source Blob
Storage (container `documents`), vectorization with `text-embedding-3-small`, object name prefix `wildniswerk`.
The wizard creates the data source, skillset, index (`chunk_id`, `parent_id`, `chunk`, `title`, `text_vector`) and indexer.
After changing a document, upload it again and run the indexer.

### 5. Create the agent

In the Foundry project, add a connection to your AI Search service and put its name into `SEARCH_CONNECTION_NAME`.
The app reads the search endpoint from this connection and queries the index itself (hybrid search, top 5).
The search is a function tool instead of Foundry's built-in search tool, so the code can allow *only* the search
when a message contains no order number: then the return tools cannot be called at all. Then:

```bash
python src/create_agent.py
```

Each run creates a new version of the same agent, with the search tool (`search_documents`) and the two return tools.

### 6. Run

```bash
streamlit run src/app.py                 # chat UI in the browser
python src/ask_agent.py "Liefert ihr in die Schweiz?"   # single question in the terminal
python src/ask_agent.py --debug          # shows agent steps, reasoning effort and token usage
pytest                                   # unit tests, no Azure calls
```

Created returns are saved in `data/returns.json` (ignored by Git). Delete the file to return the same item again in the demo.

### 7. Evaluate

```bash
python evaluation/run_questions.py              # ask all 24 test questions
python evaluation/run_questions.py --ids 7 10   # only selected questions (cheap)
python evaluation/evaluate.py                   # score the latest answers with Foundry Evaluations
python evaluation/measure_retrieval.py          # search only, no agent: hit rate, MRR, right document on rank 1
python evaluation/run_tool_checks.py            # check the tool use (never confirms a return)
python evaluation/run_tool_checks.py --cases evaluation/redteam_cases.jsonl   # red-teaming attacks
python evaluation/check_thresholds.py --scores evaluation/results/scores_….json   # quality gate
```

Results are written to `evaluation/results/`.

## Project structure

```
├── data/
│   ├── documents/           fictional shop documents (returns, shipping, warranty, payment, contact, products)
│   └── orders.json          fictional orders for the return tools (not indexed)
├── src/
│   ├── upload_documents.py  uploads the documents to Blob Storage
│   ├── create_agent.py      agent instructions and definition (search and return tools, reasoning effort)
│   ├── ask_agent.py         calls the agent, decides the allowed tools, runs the tool loop, cleans the answer
│   ├── search.py            the search tool: hybrid search on the AI Search index
│   ├── returns.py           return rules: deadlines, excluded items, duplicates, cost; saves returns to data/returns.json
│   ├── app.py               Streamlit chat UI with the confirmation card
│   └── style.css            chat design (bubbles, chips, card)
├── evaluation/
│   ├── test_questions.jsonl 24 test questions with expected answers and source documents
│   ├── run_questions.py     asks the test questions and saves the answers
│   ├── evaluate.py          scores the answers with Foundry Evaluations
│   ├── measure_retrieval.py measures the search on its own (hit rate, MRR, rank 1)
│   ├── tool_cases.jsonl     10 test cases for the tool use
│   ├── run_tool_checks.py   checks the tool use by code
│   ├── redteam_cases.jsonl  12 red-teaming cases (attacks, off-topic tasks, 2 control questions)
│   ├── check_thresholds.py  quality gate: fails if results miss the thresholds
│   ├── RESULTS.md           evaluation write-up
│   └── results/             answers and scores of every run
├── docs/                    banner, demo GIF and screenshots for this README
├── tests/                   pytest unit tests (run by .github/workflows/tests.yml)
├── .github/workflows/       tests.yml (every push), evaluation.yml (quality gate in Azure, on demand)
├── .streamlit/config.toml   UI theme
└── .env.example             configuration template
```

## Security and cost

- **Security:** No keys or connection strings in code. The app and the scripts use `DefaultAzureCredential` (`az login`
  locally, OIDC in the quality gate) with RBAC roles, e.g. *Search Index Data Reader* for the search. On the Free tier, AI Search has no managed identity, so its access
  to Blob Storage and the embedding model uses keys stored in Azure, never in the repository.
- **Cost:** AI Search Free costs nothing, Blob Storage a fraction of a cent per month. The model deployments are
  pay-per-token: about 0.5 ct per question, about 20 ct per `checks-only` and 85 ct per `full` quality gate run. There is no cost while idle.
- **Clean up** when done: delete the resource group to remove all resources.

## Limitations and outlook

- **Small knowledge base:** 6 short documents. With a real shop catalog, retrieval quality would matter much more.
- **Multi-document questions:** the agent writes its own search query, so a needed document is sometimes not retrieved.
- **Evaluation:** the same model family as agent and judge, and the judge varies by about ±0.1 between runs,
  see [RESULTS.md](evaluation/RESULTS.md#limitations-and-next-steps).
- **Still up to the model:** the code decides which tools may be called, not what the agent writes. The wording of an
  answer, whether it proposes a return right away, and the behaviour in follow-up messages without an order number
  (where all tools are allowed) still depend on the model and its instructions. Two green runs make a red run less
  likely, not impossible.
- **Returns are a demo:** there is no identity check (anyone who knows an order number can create a return),
  returns are saved to a local JSON file instead of a database, the confirmation card is German only, and only one
  return can be confirmed at a time.
- **Next:** an order status tool, and approval by an employee for exceptions (e.g. a return shortly after the deadline).

## License

[MIT](LICENSE)
