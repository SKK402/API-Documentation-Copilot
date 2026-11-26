"""
Unit tests for Repository Ingestion module.
Covers Git URL validation, repository registration, scan job tracking,
file filtering, and repository size checks.
"""
import os
import tempfile
import pytest
from app.services.ingestion_service import (
    validate_git_url,
    walk_python_files,
    get_directory_size_mb,
    create_workspace,
    cleanup_workspace,
)
from app.services.job_manager import job_manager


def test_git_url_validation():
    """Verify Git URL validation enforces valid HTTPS protocols and rejects shell attacks."""
    # Valid HTTPS URLs
    assert validate_git_url("https://github.com/fastapi/fastapi") is True
    assert validate_git_url("https://github.com/psf/requests.git") is True
    assert validate_git_url("https://gitlab.com/gitlab-org/gitlab.git") is True
    assert validate_git_url("https://bitbucket.org/atlassian/sample-repo") is True

    # Invalid / Insecure URLs
    assert validate_git_url("http://github.com/insecure/repo") is False  # Must be HTTPS
    assert validate_git_url("git@github.com:user/repo.git") is False  # SSH not allowed
    assert validate_git_url("file:///etc/passwd") is False  # Local file protocol rejected
    assert validate_git_url("ftp://server/repo") is False
    assert validate_git_url("https://github.com/repo; rm -rf /") is False  # Shell injection
    assert validate_git_url("https://github.com/repo | cat /etc/shadow") is False
    assert validate_git_url("") is False
    assert validate_git_url("just a string") is False


def test_file_filtering_and_discovery():
    """Verify walk_python_files discovers .py files while strictly skipping dependencies and caches."""
    with tempfile.TemporaryDirectory() as temp_dir:
        # Create normal python files
        os.makedirs(os.path.join(temp_dir, "app", "core"), exist_ok=True)
        main_py = os.path.join(temp_dir, "app", "main.py")
        core_py = os.path.join(temp_dir, "app", "core", "config.py")
        with open(main_py, "w") as f:
            f.write("def start(): pass\n")
        with open(core_py, "w") as f:
            f.write("def setup(): pass\n")

        # Create ignored dirs and files
        os.makedirs(os.path.join(temp_dir, "venv", "lib"), exist_ok=True)
        os.makedirs(os.path.join(temp_dir, "node_modules", "pkg"), exist_ok=True)
        os.makedirs(os.path.join(temp_dir, "__pycache__"), exist_ok=True)
        os.makedirs(os.path.join(temp_dir, ".git"), exist_ok=True)

        with open(os.path.join(temp_dir, "venv", "lib", "site.py"), "w") as f:
            f.write("pass\n")
        with open(os.path.join(temp_dir, "node_modules", "script.py"), "w") as f:
            f.write("pass\n")
        with open(os.path.join(temp_dir, "__pycache__", "main.cpython-311.pyc"), "w") as f:
            f.write("pass\n")
        with open(os.path.join(temp_dir, "README.md"), "w") as f:
            f.write("# Readme\n")

        # Discover
        discovered = list(walk_python_files(temp_dir))
        discovered_names = [p.name for p in discovered]

        assert "main.py" in discovered_names
        assert "config.py" in discovered_names
        assert "site.py" not in discovered_names  # In venv
        assert "script.py" not in discovered_names  # In node_modules
        assert len(discovered) == 2


def test_directory_size_check():
    """Verify repository size calculation works accurately."""
    with tempfile.TemporaryDirectory() as temp_dir:
        sample_file = os.path.join(temp_dir, "sample.txt")
        # Write 1 MB of dummy data
        with open(sample_file, "wb") as f:
            f.write(b"0" * (1024 * 1024))

        size_mb = get_directory_size_mb(temp_dir)
        assert 0.99 <= size_mb <= 1.05


def test_workspace_lifecycle():
    """Verify temporary workspace creation and safe cleanup."""
    ws = create_workspace("test_job_123")
    assert os.path.exists(ws)
    assert "test_job_123" in ws

    cleanup_workspace(ws)
    assert not os.path.exists(ws)


def test_job_manager_tracking():
    """Verify JobManager creates, updates, and tracks scan jobs."""
    job = job_manager.create_job("repo-uuid-999")
    assert job.job_id.startswith("job-")
    assert job.status == "PENDING"
    assert job.repository_id == "repo-uuid-999"

    # Update progress
    job_manager.update_job(job.job_id, status="IN_PROGRESS", progress="Parsing files...")
    fetched = job_manager.get_job(job.job_id)
    assert fetched.status == "IN_PROGRESS"
    assert fetched.progress == "Parsing files..."

    # Complete job
    job_manager.update_job(job.job_id, status="COMPLETED", progress="Done")
    completed = job_manager.get_job(job.job_id)
    assert completed.status == "COMPLETED"
    assert completed.completed_at is not None


@pytest.mark.asyncio
async def test_register_repository_endpoint(client):
    """Test POST /api/v1/repositories registers a valid GitHub repository."""
    payload = {
        "name": "flask",
        "git_url": "https://github.com/pallets/flask.git",
        "description": "The Python micro framework for building web applications.",
        "default_branch": "main",
    }
    response = await client.post("/api/v1/repositories", json=payload)
    assert response.status_code == 201
    data = response.json()
    assert data["name"] == "flask"
    assert data["git_url"] == "https://github.com/pallets/flask.git"
    assert data["status"] == "PENDING"
    assert "id" in data


@pytest.mark.asyncio
async def test_register_repository_invalid_url_rejected(client):
    """Test POST /api/v1/repositories rejects invalid/insecure Git URLs with 400 Bad Request."""
    invalid_payload = {
        "name": "insecure-repo",
        "git_url": "http://insecure.example.com/repo",  # Not HTTPS
    }
    response = await client.post("/api/v1/repositories", json=invalid_payload)
    assert response.status_code == 400
    assert "Invalid Git URL" in response.json()["detail"]


@pytest.mark.asyncio
async def test_register_repository_duplicate_rejected(client):
    """Test POST /api/v1/repositories rejects duplicate Git URL registration."""
    payload = {
        "name": "requests",
        "git_url": "https://github.com/psf/requests.git",
    }
    res1 = await client.post("/api/v1/repositories", json=payload)
    assert res1.status_code == 201

    res2 = await client.post("/api/v1/repositories", json=payload)
    assert res2.status_code == 400
    assert "already registered" in res2.json()["detail"]


@pytest.mark.asyncio
async def test_list_repositories_endpoint(client):
    """Test GET /api/v1/repositories returns the list of registered repositories."""
    response = await client.get("/api/v1/repositories")
    assert response.status_code == 200
    data = response.json()
    assert isinstance(data, list)


@pytest.mark.asyncio
async def test_trigger_scan_and_poll_job(client, monkeypatch):
    """Test POST /api/v1/repositories/{id}/scan and polling via GET /api/v1/jobs/{job_id}."""
    # Mock background scan task so it doesn't try to clone fake repo on background thread
    async def mock_execute_scan(job_id, repo_id):
        pass

    monkeypatch.setattr("app.api.v1.endpoints.repositories.execute_scan_task", mock_execute_scan)

    # 1. Register repo
    reg_res = await client.post(
        "/api/v1/repositories",
        json={"name": "test-repo", "git_url": "https://github.com/org/test-repo.git"},
    )
    assert reg_res.status_code == 201
    repo_id = reg_res.json()["id"]

    # 2. Trigger scan
    scan_res = await client.post(f"/api/v1/repositories/{repo_id}/scan")
    assert scan_res.status_code == 200
    job_data = scan_res.json()
    assert "job_id" in job_data
    job_id = job_data["job_id"]

    # 3. Poll job
    poll_res = await client.get(f"/api/v1/jobs/{job_id}")
    assert poll_res.status_code == 200
    poll_data = poll_res.json()
    assert poll_data["job_id"] == job_id
    assert poll_data["status"] in ("PENDING", "IN_PROGRESS", "COMPLETED", "FAILED")
