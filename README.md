# Polygon Migration Tool

A Django app that copies a problem from [Polygon](https://polygon.codeforces.com/) into our own PostgreSQL
database and uploads its test files to cloud storage (AWS S3 by default).

- How each button works, end to end: [DOCUMENTATION.md](DOCUMENTATION.md)
- Problems I found and the edge-case answers: [ISSUES.md](ISSUES.md)

## Setup

You need Python 3.10+, Docker (for PostgreSQL and Redis), a Polygon API key and an S3 bucket.

```bash
# 1. PostgreSQL (port 5433) and Redis (port 6380)
docker compose up -d

# 2. Python packages
python -m venv .venv && source .venv/bin/activate
pip install -r requirement.txt

# 3. Configuration
cd PolygonMigration
cp .env.example .env         # then fill in the Polygon and storage values

# 4. Database and admin user
python manage.py migrate
python manage.py createsuperuser

# 5. Run
python manage.py runserver   # http://localhost:8000/
```

Two things that cost me time:

- `.env` must be in `PolygonMigration/`, next to `manage.py`. In the repository root it is not read.
- The app refuses to start if `POLYGON_API_KEY` or `POLYGON_API_SECRET` is missing, so fill `.env` before
  running `migrate`.

## Using it

1. Log in at `/users/login/` with the superuser's email and password (staff accounts only).
2. Enter the Polygon problem ID and click **Fetch Problem**.
3. Pick a difficulty and tags, then click **Create/Update problem in Database**.
4. Click **Migrate Test Description to Database** (below the test table).
5. Click **Upload Test Cases to Cloud Storage**.

Steps 4 and 5 are disabled until step 3 has been done once for that problem.

The problem on Polygon needs a built package in state READY, and its tests must be in the testset
named `tests`.

## Cloud storage

The provider is picked with `STORAGE_PROVIDER` in `.env`. All provider code is in
`PolygonMigration/problems/storage.py` behind one class, `StorageBackend`. The migration code never imports
boto3 or the Azure SDK directly.

| `STORAGE_PROVIDER` | Variables |
|---|---|
| `s3` | `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_STORAGE_BUCKET_NAME`, `AWS_S3_REGION_NAME` |
| `minio`, `r2` | same as `s3`, plus `AWS_S3_ENDPOINT_URL` |
| `azure` | `AZURE_STORAGE_ACCOUNT_URL`, `AZURE_TENANT_ID`, `AZURE_CLIENT_ID`, `AZURE_USERNAME`, `AZURE_PASSWORD`, `AZURE_CONTAINER_NAME` |

For S3, the IAM user needs `s3:PutObject`, `s3:ListBucket` and `s3:DeleteObject` on the bucket.

I use S3 and tested that backend against a real bucket. The Azure class is the starter's Azure code moved
behind the same interface. I do not have an Azure account, so that path is not tested against a real
container.

Files are written like this, where `problem_id` is the ID in our database (not the Polygon ID):

```
test_cases/{problem_id}/01      # input of test 1
test_cases/{problem_id}/01.a    # expected output of test 1
```

To add another provider: subclass `StorageBackend`, implement `put_object` and `delete_prefix`, and add
it to `PROVIDERS` in `storage.py`.

### Checking an upload

After step 5 the page shows how many tests were uploaded and the folder name. Open the bucket in the AWS
console, go to `test_cases/<problem_id>/`, and open `01` and `01.a`. They should match test 1 on the page.

## Tests

```bash
cd PolygonMigration
python manage.py test problems
```

The tests use a fake Polygon client and a fake storage backend, so they need PostgreSQL but no Polygon,
Redis or AWS access.

## Layout

```
docker-compose.yml        PostgreSQL and Redis for local development
requirement.txt
PolygonMigration/
    manage.py, .env.example
    PolygonMigration/     settings and root URLs
    problems/             the migration page, Polygon client, storage backends, models, tests
    users/                email login and the custom user model
    contents/             Topic model (only referenced by the user model)
```
