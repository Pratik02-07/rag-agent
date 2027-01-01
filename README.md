# RAG AI Agent

[![Scan, publish and deploy](https://github.com/Pratik02-07/rag-agent/actions/workflows/deploy-dockerhub.yml/badge.svg)](https://github.com/Pratik02-07/rag-agent/actions/workflows/deploy-dockerhub.yml)

A full-stack application that enables users to upload PDF documents and interact with them through a chat interface using Retrieval-Augmented Generation (RAG) technology.

![RAG AI Agent Architecture](image.png)

## Table of Contents
- [Overview](#overview)
- [Deployment architecture](#deployment-architecture)
  - [EC2 services](#ec2-services)
  - [Release and rollback](#release-and-rollback)
- [Screenshots](#screenshots)
- [Features](#features)
- [Tech Stack](#tech-stack)
- [Project Structure](#project-structure)
- [Getting Started](#getting-started)
  - [Prerequisites](#prerequisites)
  - [Docker Setup](#docker-setup)
  - [CI and EC2 deployment](#ci-and-ec2-deployment)
  - [Automatic rollback](#automatic-rollback)
  - [API](#api)


## Overview

RAG AI Agent combines the power of Retrieval-Augmented Generation (RAG) with an intuitive interface, enabling users to upload PDF documents and interact with them through natural, conversational queries. By leveraging advanced embeddings, intelligent document retrieval, and AI-powered generation, it delivers accurate, context-aware responses grounded in the source material.

---

## Deployment architecture

The diagram above shows how the app indexes PDFs and answers questions.
The following diagrams show where the services run and how a release reaches EC2.

### EC2 services

Nginx receives browser traffic on the EC2 host. Only host processes can reach
the published UI and API ports. Ollama stays on the Docker network.

```mermaid
flowchart TD
    user["Browser"] -->|HTTP| proxy
    subgraph ec2["AWS EC2"]
        proxy["Nginx · port 80"]
        subgraph stack["Docker Compose · rag-network"]
            ui["Next.js · 3000"]
            api["Flask and Gunicorn · 5000"]
            model["Ollama · 11434"]
        end
        proxy -->|"/"| ui
        proxy -->|"/api/"| api
        api -->|"Embeddings and answers"| model
        api --> files[("Uploaded PDFs")]
        api --> indexdb[("ChromaDB index")]
        model --> weights[("Model files")]
    end
```

### Release and rollback

Only a push to `main` starts an EC2 deployment. Earlier failures stop the
pipeline before it replaces any containers.

```mermaid
flowchart TD
    git["Push to main"] --> tests["GitHub Actions · tests and Trivy dependency scans"]
    tests --> build["Buildx · build and scan both images with Trivy"]
    build --> hub["Docker Hub · publish a versioned image pair"]
    hub --> ssm["GitHub OIDC · AWS Systems Manager"]
    ssm --> prepare["EC2 · validate configuration and pull both images"]
    prepare --> start["Start the candidate with Docker Compose"]
    start --> check{"Startup and health checks pass?"}
    check -->|Yes| save["Record the healthy release"]
    check -->|No| known{"Earlier healthy release available?"}
    known -->|Yes| restore["Restore cached images and previous Compose files"]
    restore --> recheck{"Recovery checks pass?"}
    recheck -->|Yes| recovered["Previous release serving · deployment failed"]
    known -->|No| inspect["Deployment failed · inspect EC2"]
    recheck -->|No| inspect
```

## Screenshots

### PDF indexing on EC2

The app indexed all five pages of `PreCAT_Syllabus.pdf` into 24 chunks. The chat
panel shows the first question being processed.

![RAG AI Agent showing the indexed PDF and a question in the chat panel](images/1.png)

### GitHub Actions deployment

[Workflow run #16](https://github.com/Pratik02-07/rag-agent/actions/runs/53020835107)
published both Docker images and deployed commit `d6bd346` to EC2. The deployment
passed its health checks.

![GitHub Actions showing successful build-and-push and deploy-ec2 jobs](images/3.png)

## Features

* 📄 **Smart PDF Ingestion** – Upload any PDF and let the backend automatically parse, chunk, and embed its content using **Nomic Embeddings** for optimal retrieval performance.
* 🔍 **Enhanced RAG Pipeline** – Combines **ChromaDB vector search** with **LangChain’s retrieval chain** for lightning-fast, contextually accurate responses.
* 🧠 **Context-Persistent Conversations** – Maintains chat memory across queries to deliver answers that understand the full conversation history.
* ⚙️ **Backend-Optimized Processing** – Uses a refined document chunking strategy, async embedding generation, and caching to reduce response time.
* 🤖 **AI-Powered Insights** – Integrates **Mistral** & **Nomic-embed-text** for high-quality, context-aware natural language generation.
* 🎨 **Responsive UI** – Built with **Next.js, TailwindCSS, and Shadcn UI** for a clean, modern user experience.


---

## Tech Stack

```
Frontend                                                             Backend

- Next.js 15.4.2                                                      - Python
- React 19.1.0                                                        - Flask
- TypeScript                                                          - LangChain    
- Tailwind CSS                                                        - ChromaDB
- Shadcn UI Components                                                - PyPDF Loader

The application uses:
- Mistral: For text generation and chat responses
- Nomic-embed-text: For generating document embeddings
```

## Project Structure

```
rag-agent/
├── Fe-rag/                 # Frontend application
│   ├── src/
│   │   ├── app/           # Next.js pages
│   │   ├── components/    # React components
│   │   └── lib/          # Utility functions
│   ├── public/            # Static assets
│   └── package.json       # Frontend dependencies
│
├── be-rag/                # Backend application
│   ├── app.py            # Main Flask application
│   ├── populate_DB.py    # Database population logic
│   ├── query_DB.py       # Query handling
│   └── requirements.txt   # Backend dependencies
```


## Getting Started

### Prerequisites

- Docker Desktop or Docker Engine 28+ with Compose v2.24.4 or newer
- At least 8 GB RAM is recommended for CPU-based Ollama inference
- At least 30 GB of available disk space for images, models, PDFs, and ChromaDB

### Docker Setup

The recommended way to run the complete application is Docker Compose. The stack includes the Next.js frontend, Flask/Gunicorn backend, ChromaDB persistence, uploaded-PDF persistence, and Ollama.

#### Option A: Build and Run Locally
From the repository root:

```bash
docker compose up -d --build
```

#### Option B: Run Using Pre-Built Docker Hub Images
The workflow publishes the application images after the dependency and image checks pass.

| Service | Docker Hub Image | Port |
| :--- | :--- | :--- |
| **Backend** | `docker pull pratik0207/rag-backend:latest` | `5000` |
| **Frontend** | `docker pull pratik0207/rag-frontend:latest` | `3000` |

To run the production stack directly with pre-built images:
```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --pull always --no-build
```

#### Model Provisioning
The deployment script downloads the required models automatically. For manual Docker Compose deployments, download them into the persistent Ollama volume:

```bash
docker exec -it ollama ollama pull gemma2:2b
docker exec -it ollama ollama pull nomic-embed-text
```

Open the application at [http://127.0.0.1:3000](http://127.0.0.1:3000) on the Docker host.
The UI and API bind to loopback only. Ollama is reachable inside the Compose network as
`http://ollama:11434` and has no published host port. Host Nginx forwards `/` and `/api/`.

Check service and backend health:

```bash
docker compose ps
curl http://localhost:5000/api/health
```

On Windows PowerShell, use this health check instead:

```powershell
Invoke-RestMethod http://localhost:5000/api/health
```

Useful commands:

```bash
# Follow service logs
docker compose logs -f backend
docker compose logs -f frontend
docker compose logs -f ollama

# Rebuild after code changes
docker compose up -d --build

# Stop containers while preserving data
docker compose down
```

The named volumes preserve uploaded PDFs, ChromaDB, and Ollama models:

- `rag-upload-data`
- `rag-chroma-data`
- `ollama-data`

Do not use `docker compose down -v` unless you intentionally want to delete all persistent application data.

### CI and EC2 deployment

[GitHub Actions](.github/workflows/deploy-dockerhub.yml) runs delivery tests and uses
Trivy to check the npm lockfile and pinned Python dependencies. Buildx loads both
Linux AMD64 images locally with separate caches. Trivy then scans each final image,
including installed dependencies. Missing package inventories, scanner errors and
fixable HIGH or CRITICAL vulnerabilities prevent publishing. Keep the Python pins
in sync with tested versions whenever dependencies change.

| Event | Scan and build | Docker Hub | EC2 |
| --- | --- | --- | --- |
| Pull request to `main` | Yes | No | No |
| Git tag or manual run | Yes | Supplied or generated tag | No |
| Push to `main` | Yes | Release tag, version and `latest` | Automatic after publishing |


### API

The backend is available at [http://localhost:5000](http://localhost:5000):

- `GET /api/health` checks Ollama and ChromaDB availability.
- `POST /api/upload` accepts a PDF using the multipart field `file` and indexes it automatically.
- `GET /api/documents` lists PDFs in persistent storage.
- `DELETE /api/documents/<filename>` deletes a PDF and its indexed ChromaDB chunks.
- `POST /api/query` accepts `{ "question": "..." }` and returns an answer with source filenames and page numbers.


---
## Contributors

* [Omkar](https://github.com/omkarbhosale-dev)
* [Rahul](https://github.com/rahulvirale)
* [Pratik](https://github.com/Pratik02-07)
