<p align="center">
  <h1 align="center">📁 FileQL</h1>
  <p align="center"><strong>File-based Text-to-SQL for Modern AI Agents</strong></p>
  <p align="center">
    <em>Convert natural language to SQL without vector databases</em>
  </p>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.10+-blue?style=for-the-badge&logo=python" alt="Python">
  <img src="https://img.shields.io/badge/Next.js-14-black?style=for-the-badge&logo=next.js" alt="Next.js">
  <img src="https://img.shields.io/badge/FastAPI-0.100+-green?style=for-the-badge&logo=fastapi" alt="FastAPI">
  <img src="https://img.shields.io/badge/License-MIT-yellow?style=for-the-badge" alt="License">
</p>

---

## 🤔 Why FileQL?

**Traditional Text-to-SQL systems rely on vector RAG** — but [Claude Code found that iterative file search beats vector embeddings](https://x.com/alexalbert__/status/xyz) for navigating large codebases.

**FileQL applies this insight to databases:**
- 📄 Exports database schemas as **human-readable YAML files**
- 🔍 Uses **Full-Text Search (FTS)** instead of vector embeddings
- 🤖 Works seamlessly with **any AI agent** (Claude, GPT, etc.)
- 🔒 **100% local** — no external vector DB, no privacy concerns

---

## ✨ Features

| Feature | Description |
|---------|-------------|
| 🗃️ **Schema Export** | One-click export of database schemas to YAML/JSON |
| 🧠 **AI Enrichment** | Auto-generate column descriptions using LLMs |
| 🔍 **Smart Search** | FTS-powered table discovery (no embeddings needed) |
| 💬 **Natural Language** | Convert questions to SQL with conversation context |
| 🔌 **Multi-Database** | PostgreSQL, MySQL, Snowflake, and more |
| 📊 **Large Schemas** | Partition support for tables with 100+ columns |

---

## 🚀 Quick Start

### Prerequisites
- Python 3.10+
- Node.js 18+
- Database connection (PostgreSQL, MySQL, etc.)

### 1. Clone the Repository
```bash
git clone https://github.com/MKCodeshere/FileQL.git
cd FileQL
```

### 2. Backend Setup
```bash
cd backend

# Create virtual environment
python -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt

# Configure environment
cp .env.example .env
# Edit .env and add your LLM API key

# Run the server
python run.py
```

### 3. Frontend Setup
```bash
cd frontend

# Install dependencies
npm install

# Run development server
npm run dev
```

### 4. Open the App
Navigate to **http://localhost:3000** in your browser.

---

## 📖 How It Works

```
┌─────────────────────────────────────────────────────────────────┐
│                        FileQL Workflow                          │
├─────────────────────────────────────────────────────────────────┤
│                                                                 │
│   1. CONNECT         2. EXPORT          3. ENRICH               │
│   ───────────       ─────────          ─────────                │
│   Database    →    YAML Files    →    AI Descriptions          │
│                                                                 │
│   4. QUERY           5. GENERATE        6. EXECUTE              │
│   ─────────          ──────────         ─────────               │
│   Natural     →     FTS Search    →    SQL + Results            │
│   Language          + LLM                                       │
│                                                                 │
└─────────────────────────────────────────────────────────────────┘
```

### Schema as Files
```yaml
# users.yaml
table_name: users
description: "User account information"
columns:
  - name: user_id
    type: INTEGER
    description: "Primary key, auto-incremented"
  - name: email
    type: VARCHAR(255)
    description: "User's email address for authentication"
```

---

## 🛠️ Configuration

### Environment Variables

| Variable | Description | Default |
|----------|-------------|---------|
| `FILEQL_DEFAULT_LLM_PROVIDER` | LLM provider (openai, groq, anthropic) | `openai` |
| `FILEQL_DEFAULT_LLM_MODEL` | Model name | `gpt-4o` |
| `FILEQL_DEFAULT_LLM_API_KEY` | Your API key | — |
| `FILEQL_FTS_TOP_K_TABLES` | Tables to retrieve per query | `10` |

See [.env.example](backend/.env.example) for all options.

---

## 📁 Project Structure

```
FileQL/
├── backend/
│   ├── fileql/
│   │   ├── api/          # FastAPI routes
│   │   ├── core/         # Core logic (schema, query, session)
│   │   ├── db/           # Database connectors
│   │   └── llm/          # LLM integration
│   ├── requirements.txt
│   └── run.py
├── frontend/
│   ├── src/
│   │   ├── app/          # Next.js pages
│   │   └── components/   # React components
│   └── package.json
└── docker-compose.yml
```

---

## 🔧 Supported Databases

| Database | Status | Connection String Example |
|----------|--------|---------------------------|
| PostgreSQL | ✅ | `postgresql://user:pass@host:5432/db` |
| MySQL | ✅ | `mysql://user:pass@host:3306/db` |
| Snowflake | ✅ | `snowflake://user:pass@account/db` |
| SQLite | ✅ | `sqlite:///path/to/db.sqlite` |

---

## 🤝 Contributing

Contributions are welcome! Please feel free to submit a Pull Request.

1. Fork the repository
2. Create your feature branch (`git checkout -b feature/AmazingFeature`)
3. Commit your changes (`git commit -m 'Add some AmazingFeature'`)
4. Push to the branch (`git push origin feature/AmazingFeature`)
5. Open a Pull Request

---

## 📄 License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.

---

## 🙏 Acknowledgments

- Inspired by [Claude Code's approach](https://x.com/alexalbert__/status/xyz) to avoiding vector RAG
- Built with ❤️ by [MKCodeshere](https://github.com/MKCodeshere)

---

<p align="center">
  <strong>⭐ Star this repo if you find it useful!</strong>
</p>
