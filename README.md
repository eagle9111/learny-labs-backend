# Learny Labs — Backend Service

[![FastAPI](https://img.shields.io/badge/FastAPI-0.112+-009688?style=flat-square&logo=fastapi)](https://fastapi.tiangolo.com/)
[![Python](https://img.shields.io/badge/Python-3.11+-3776AB?style=flat-square&logo=python)](https://www.python.org/)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-15+-4169E1?style=flat-square&logo=postgresql)](https://www.postgresql.org/)
[![Gemini](https://img.shields.io/badge/Google_Gemini-2.5_%2F_3.5_Flash-8E75B2?style=flat-square&logo=googlecloud)](https://ai.google.dev/)
[![Cloudflare R2](https://img.shields.io/badge/Cloudflare-R2_Storage-F38020?style=flat-square&logo=cloudflare)](https://www.cloudflare.com/)

The **Learny Labs Backend** is a high-performance, asynchronous FastAPI service that powers an interactive, real-time AI tutor. It features text and tool stream synthesis via Server-Sent Events (SSE), Whisper-powered speech-to-text transcription, Cloudflare R2 object storage for educational materials, and robust PostgreSQL session archiving.

---

## 🌟 Key Features

- **⚡ Real-Time SSE Streaming Engine**: Streams AI responses token-by-token alongside autonomous tool activations over Server-Sent Events (`text/event-stream`).
- **🛠️ Autonomous Agent Educational Tools**:
  - **`search_image`**: Queries Wikipedia & Wikimedia Commons API to fetch educational diagrams, historical references, and visual assets.
  - **`board_grid`**: Dynamically updates the interactive digital blackboard layout.
  - **`question_analyzer`**: Assesses student question complexity, target subject, and pedagogical goal.
  - **`student_intent`**: Real-time monitoring of student comprehension and engagement level.
- **🎙️ Speech-To-Text (Whisper STT)**: Integrates `faster-whisper` for fast, local/remote voice-to-text transcriptions with zero third-party API transcription cost.
- **📦 Cloud Object Storage**: Cloudflare R2 integration via `boto3` for high-throughput, zero-egress fee document uploads (PDFs, images).
- **🔒 Security & Auth**: Full JWT authentication pipeline (Access + Refresh tokens), token blacklisting for revocation, and Google OAuth 2.0 ID token verification.
- **🗄️ Relational Database & Migrations**: SQLAlchemy 2.0 async/sync models with schema versioning managed by Alembic.

---

## 🏗️ Architecture & Technology Stack

| Layer | Technologies |
| :--- | :--- |
| **Framework** | FastAPI, Uvicorn, Pydantic v2 |
| **Database & ORM** | PostgreSQL, SQLAlchemy 2.0, Alembic |
| **Artificial Intelligence** | Google GenAI SDK (`gemini-2.5-flash` / `gemini-3.5-flash-lite`) |
| **Speech Recognition** | `faster-whisper` (Python STT Engine) |
| **Cloud Storage** | Cloudflare R2 (S3-compatible API via `boto3`) |
| **Authentication** | PyJWT (`python-jose`), Passlib (Bcrypt), Google Auth |

---

## 📁 Repository Structure

```
backend/
├── alembic/                  # Database migration scripts & env configuration
│   └── versions/             # Migration revisions
├── app/
│   ├── agent/                # AI Agent logic, prompt builders & tool engines
│   │   ├── services/         # Context, memory, and scope pipeline services
│   │   └── tools/            # Board grid, image search, and intent tools
│   ├── api/
│   │   └── v1/
│   │       └── routes/       # API endpoints (auth, classroom, docs, sessions, STT)
│   ├── common/               # Enums & application constants
│   ├── core/                 # App configuration, rate limiting, LLM client setup
│   ├── db/                   # Database engine setup & session handlers
│   ├── models/               # SQLAlchemy ORM database models
│   ├── schemas/              # Pydantic request/response validation schemas
│   ├── security/             # JWT utility functions & security dependencies
│   └── services/             # Core & Agent business logic handlers
├── alembic.ini               # Alembic configuration
├── pyrightconfig.json        # Python typing configuration
└── requirements.txt          # Production dependencies
```

---

## ⚙️ Environment Variables Setup

Create a `.env` file in the `backend/` directory with the following variables:

```env
# Server & Environment
CORS_ORIGINS=http://localhost:3000,http://localhost:5173

# Database Connection
DATABASE_URL=postgresql://postgres:postgres@localhost:5432/learny_labs

# JWT Authentication
JWT_SECRET_KEY=your_super_secret_jwt_access_key
JWT_REFRESH_SECRET_KEY=your_super_secret_jwt_refresh_key
JWT_ALGORITHM=HS256
ACCESS_TOKEN_EXPIRE_MINUTES=15
REFRESH_TOKEN_EXPIRE_DAYS=30

# Google OAuth Credentials
GOOGLE_CLIENT_ID=your_google_client_id.apps.googleusercontent.com
GOOGLE_CLIENT_SECRET=your_google_client_secret

# Google Gemini AI Config
GEMINI_API_KEY=your_gemini_api_key
GEMINI_MODEL=gemini-3.5-flash-lite

# Cloudflare R2 Storage Config
CLOUDFLARE_ACCOUNT_ID=your_cloudflare_account_id
CLOUDFLARE_R2_ACCESS_KEY_ID=your_r2_access_key_id
CLOUDFLARE_R2_SECRET_ACCESS_KEY=your_r2_secret_access_key
CLOUDFLARE_R2_BUCKET_NAME=learny-labs
CLOUDFLARE_R2_PUBLIC_URL=https://pub-your_id.r2.dev

# Whisper STT Settings (Optional)
WHISPER_MODEL=base
WHISPER_API_URL=              # Leave empty for local execution
```

---

## 🚀 Getting Started

### Prerequisites

- **Python**: 3.11 or higher
- **PostgreSQL**: 15 or higher running locally or in Docker
- **FFmpeg**: Required for audio processing with Whisper STT (`sudo apt install ffmpeg` on Ubuntu/Debian)

### Installation & Execution

1. **Navigate to backend directory**:
   ```bash
   cd backend
   ```

2. **Create and activate a virtual environment**:
   ```bash
   python3 -m venv venv
   source venv/bin/activate  # On Windows: venv\Scripts\activate
   ```

3. **Install dependencies**:
   ```bash
   pip install -r requirements.txt
   ```

4. **Run Database Migrations**:
   ```bash
   alembic upgrade head
   ```

5. **Start the FastAPI Development Server**:
   ```bash
   uvicorn app.main:app --reload
   ```

   The backend will be live at `http://localhost:8000`. You can inspect the interactive Swagger API documentation at `http://localhost:8000/docs`.

---

## 📡 API Endpoints Overview

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `POST` | `/api/v1/auth/register` | Register a new user account |
| `POST` | `/api/v1/auth/login` | Email/Password login |
| `POST` | `/api/v1/auth/google` | Google OAuth token authentication |
| `POST` | `/api/v1/auth/refresh` | Issue new access token via refresh token |
| `POST` | `/api/v1/auth/logout` | Revoke active JWT tokens |
| `POST` | `/api/v1/classroom/{session_id}/chat` | SSE streaming endpoint for interactive AI tutor session |
| `POST` | `/api/v1/classroom/transcribe` | Transcribe audio files using Whisper STT |
| `GET` | `/api/v1/sessions/` | Fetch user session dashboard & past sessions |
| `POST` | `/api/v1/documents/` | Upload session documents to Cloudflare R2 |

---

## 📄 License

This project is open-source under the MIT License.
