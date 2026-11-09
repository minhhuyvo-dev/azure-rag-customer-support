# Wildniswerk – RAG Customer Support Assistant

[![tests](https://github.com/minhhuyvo-dev/azure-rag-customer-support/actions/workflows/tests.yml/badge.svg)](https://github.com/minhhuyvo-dev/azure-rag-customer-support/actions/workflows/tests.yml)

A customer support assistant for **Wildniswerk**, a fictional outdoor online shop. It answers questions about
returns, shipping, warranty, payment and products **only from the shop's own documents**, cites its sources
and says so when something is not in the documents instead of guessing.

Built with **Azure AI Search** (vector search), a **Microsoft Foundry agent** (gpt-5.4-mini) and **Streamlit**,
and measured with **Foundry Evaluations**.

> Wildniswerk and all of its documents, products and prices are fictional and were written for this project.
> Wildniswerk is modeled as a German shop serving Germany, Austria and Switzerland, so the documents, the UI and the
> assistant's default language are German. Customers who write in English get answers in English.

<p align="center">
  <img src="docs/screenshots/chat.png" width="600" alt="Chat: a customer in Austria asks about exchanging a jacket, the assistant answers with return cost, free reshipping and sources">
  <br>
  <em>A customer in Austria wants to exchange a jacket. The assistant combines return, product and shipping rules
  from three documents, handles the follow-up question and lists its sources below each answer.</em>
</p>

## Highlights

- **Grounded answers with sources:** every answer is based on retrieved document chunks and lists the source files below it.
- **Honest about gaps:** questions outside the documents (phone number, store locations, tent pitching tips) are declined instead of answered from general knowledge.
- **Conversation-aware:** follow-up questions ("And how heavy is it?"), corrections and topic changes; answers in German or English.
- **Measured, not just built:** 24 test questions, 4 evaluation runs, each change justified by individual answers, see [Evaluation](#evaluation).
- **No keys in code:** own scripts sign in with `az login` (`DefaultAzureCredential`), the agent reaches AI Search through a managed identity and RBAC.

## Screenshots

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
        Client --> Agent["Foundry agent<br/>gpt-5.4-mini"]
    end

    Index -->|"top 5 chunks<br/>hybrid search"| Agent
    Client -.->|"24 test<br/>questions"| Eval["3 · Evaluation<br/>Foundry Evaluations"]
```

**Indexing:** The Markdown documents are uploaded to Blob Storage. An AI Search indexer splits them into chunks
of up to 2,000 characters (500 characters overlap), creates an embedding for each chunk with `text-embedding-3-small`
and stores both in the index.

**Per question:** The Streamlit app passes the question to `ask_agent()`, which calls the Foundry agent. The agent
runs a hybrid search (vector + keyword) on the index, signed in with its managed identity, answers only from the
retrieved chunks and returns citations. `ask_agent()` turns the source line into a source list and keeps the
response ID so follow-up questions have the conversation context.

**Evaluation:** `run_questions.py` sends the 24 test questions through the same `ask_agent()` function the app uses,
and `evaluate.py` scores the answers with Foundry Evaluations.

### Flow of a single question

```mermaid
sequenceDiagram
    autonumber
    actor User as Customer
    participant App as Streamlit app
    participant Client as ask_agent.py
    participant Agent as Foundry agent<br/>(gpt-5.4-mini)
    participant Search as Azure AI Search

    User->>App: question
    App->>Client: ask_agent(question, previous_response_id)
    Client->>Agent: language hint + question<br/>(tool_choice="required")
    Note over Agent: reasoning (effort "low")
    Agent->>Search: hybrid search query
    Search-->>Agent: top 5 chunks
    Note over Agent: reasoning over the chunks
    Agent-->>Client: answer + citations + response ID
    Note over Client: clean_answer():<br/>remove source line,<br/>collect file names
    Client-->>App: text, sources, response ID
    App-->>User: answer with source list
```

## Tech stack

| Component | Service / library | Purpose |
|---|---|---|
| Documents | Azure Blob Storage | Source files for the index |
| Retrieval | Azure AI Search (Free tier) | Chunking, embeddings, hybrid vector + keyword search |
| Embeddings | text-embedding-3-small (Global Standard) | Vector representation of chunks and queries |
| Agent | Microsoft Foundry prompt agent, gpt-5.4-mini (Global Standard) | Answers from search results, citations, follow-ups |
| SDK | `azure-ai-projects`, `azure-identity`, `azure-storage-blob` | Create and call the agent, sign in, upload |
| UI | Streamlit | Chat interface |
| Quality | Foundry Evaluations | Groundedness, relevance, response completeness |
| Tests | pytest, GitHub Actions | Answer cleaning, search output formatting and language detection on every push (no Azure needed) |

## Evaluation

24 test questions in 11 categories (simple facts, multiple documents, product advice, not in documents, prompt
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

Full write-up: [evaluation/RESULTS.md](evaluation/RESULTS.md)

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
| Managed identity of the Foundry resource / project | Search Index Data Contributor, Search Service Contributor | AI Search service | Agent searches the index |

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

In the Foundry project, add a connection to your AI Search service and put its name into `SEARCH_CONNECTION_NAME`. Then:

```bash
python src/create_agent.py
```

Each run creates a new version of the same agent.

### 6. Run

```bash
streamlit run src/app.py                 # chat UI in the browser
python src/ask_agent.py "Liefert ihr in die Schweiz?"   # single question in the terminal
python src/ask_agent.py --debug          # shows agent steps, reasoning effort and token usage
pytest                                   # unit tests, no Azure calls
```

### 7. Evaluate

```bash
python evaluation/run_questions.py              # ask all 24 test questions
python evaluation/run_questions.py --ids 7 10   # only selected questions (cheap)
python evaluation/evaluate.py                   # score the latest answers with Foundry Evaluations
```

Results are written to `evaluation/results/`.

## Project structure

```
├── data/documents/          fictional shop documents (returns, shipping, warranty, payment, products)
├── src/
│   ├── upload_documents.py  uploads the documents to Blob Storage
│   ├── create_agent.py      agent instructions and definition (search tool, reasoning effort)
│   ├── ask_agent.py         calls the agent, cleans the answer, extracts sources and search context
│   └── app.py               Streamlit chat UI
├── evaluation/
│   ├── test_questions.jsonl 24 test questions with expected answers
│   ├── run_questions.py     asks the test questions and saves the answers
│   ├── evaluate.py          scores the answers with Foundry Evaluations
│   ├── RESULTS.md           evaluation write-up
│   └── results/             answers and scores of every run
├── tests/                   pytest unit tests (run by .github/workflows/tests.yml)
├── .streamlit/config.toml   UI theme
└── .env.example             configuration template
```

## Security and cost

- **Security:** No keys or connection strings in code. Own scripts use `DefaultAzureCredential` (`az login`), the agent
  uses the managed identity of the Foundry resource. On the Free tier, AI Search has no managed identity, so its access
  to Blob Storage and the embedding model uses keys stored in Azure, never in the repository.
- **Cost:** AI Search Free costs nothing, Blob Storage a fraction of a cent per month. The model deployments are
  pay-per-token: about 0.5 ct per question and 30–50 ct per full evaluation run. There is no cost while idle.
- **Clean up** when done: delete the resource group to remove all resources.

## Limitations and outlook

- **Small knowledge base:** 5 documents, 10 chunks. With a real shop catalog, retrieval quality would matter much more.
- **Multi-document questions:** the agent writes its own search query, so a needed document is sometimes not retrieved.
- **Evaluation:** one run per configuration and the same model as agent and judge, see [RESULTS.md](evaluation/RESULTS.md#limitations-and-next-steps).
- **Next:** give the agent tools (e.g. creating a return request) with human approval before any action is executed.

## License

[MIT](LICENSE)
