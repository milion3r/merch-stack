# Final AI Stack - Tasks & Roadmap

## 🚀 Setup & Launch (Migration Phase)
- [ ] **Environment Configuration**
  - Create `.env` file from `.env.example`.
  - Populate secrets (Postgres, Hasura Admin, Prefect API Key).
  - Verify `PREFECT_API_URL` points to Docker service name.
- [ ] **Docker Network**
  - Create external networks if not exists:
    ```bash
    docker network create prefect-ai-network
    docker network create prefect-scrapecraft-network
    ```
- [ ] **Build & Start**
  - Run build: `docker-compose build`
  - Start services: `docker-compose up -d`
  - Verify running containers: `docker ps`

## 🧪 Testing & Verification
| Service | URL | Expected Status |
|---------|-----|-----------------|
| **Prefect UI** | `http://localhost:4200` | Dashboard loads |
| **Hasura Console** | `http://localhost:8080` | Login screen / Console |
| **Grafana** | `http://localhost:3000` | Login screen (admin/admin) |
| **Prometheus** | `http://localhost:9090` | Graph UI |
| **PyInvoke API** | `http://localhost:8081/health` | JSON "ok" |
| **MD Parser** | `http://localhost:8091/health` | JSON "ok" |

- [ ] **Integration Tests**
  - Run a sample Flow in Prefect.
  - Test MD Parser via curl: `curl -X POST http://localhost:8091/parse ...`
  - Check Postgres connection from Hasura.

## 🛠 Maintenance & Development
- [ ] **Port Indexing** (See Dev-Dashboard)
  - Map all local ports to services to avoid conflicts.
- [ ] **Backup Strategy**
  - Configure automatic dumps of Postgres data volume.
- [ ] **Code Cleanup**
  - Remove unused files from `worker/` directory.
  - Standardize Python dependencies in `pyproject.toml` (if converting from requirements.txt).
