# How the Polygon Migration Tool Works

This is written for someone joining the team who has to follow a click from the browser down to the
database or to an external service. Setup steps are in [README.md](README.md).

File paths below are relative to the `PolygonMigration/` folder (the one with `manage.py`).

## The short version

The tool copies one problem from Polygon into our system. The data ends up in three places:

| Where | What goes there | Why |
|---|---|---|
| PostgreSQL | Problem details, tags, sample tests, and a short preview of every test | The website and the admin read from here |
| Cloud storage (S3) | The full input and answer file of every test, plus the custom checker | The judge reads from here |
| Redis | A 30-minute copy of the tests downloaded from Polygon | Only so the next button does not download them again |

Two things about the code that are worth knowing before reading the flows:

1. **There is one page and one view.** Apart from login, every button is a form that POSTs to `/`,
   and all of them land in `index()` in `problems/views.py`. The view decides what to do from a hidden
   field in the form (`migrate_to_db`, `migrate_test_cases_to_db` or `migrate_to_storage`). There is no
   JavaScript API; each click reloads the whole page.
2. **Every click fetches the problem again.** Whatever button is pressed, `index()` first pulls the
   problem from Polygon again to redraw the page, and then does the extra work for that button. So "Fetch"
   is really the first part of every other flow.

Main files:

| File | What is in it |
|---|---|
| `users/views.py`, `users/backends.py` | Login and logout |
| `problems/views.py` | `index()` (all four actions) and `parse_problem_html()` |
| `problems/polygon_api.py` | `PolygonAPI`: Polygon calls, request signing, Redis cache, checker compile, storage upload loop |
| `problems/storage.py` | `StorageBackend`, `S3Storage`, `AzureStorage`, `get_storage()` |
| `problems/models.py` | `Problem`, `ProblemTag`, `SampleTestCase`, `ProblemTestCase` |
| `problems/templates/problems/index.html` | The page and its JavaScript (tags picker, loading overlay) |

---

## 1. User flows

### 1.1 Login

1. **What the user does:** opens `/`. They are not logged in, so `index()` redirects them to
   `/users/login/` (the `user_passes_test` decorator on `index`). They enter email and password and click
   **Login**.
2. **What the browser sends:** `POST /users/login/` with `email`, `password` and the CSRF token.
3. **What the backend does** (`users/views.py`, `login_view`):
   1. If the visitor already has a session, it logs them out first.
   2. Calls `authenticate()`. Django tries `users.backends.EmailBackend`, which looks up the user by email
      and checks the password hash and `is_active`.
   3. If the user exists but `is_staff` is false, it shows "You do not have staff access."
   4. Otherwise it calls `login()` and redirects to `/`.
4. **External APIs:** none.
5. **Database:** reads `users_user`; writes a row in `django_session` (the session lasts one day,
   `SESSION_COOKIE_AGE` in `settings.py`) and updates `last_login`.
6. **What the user sees:** the "Hatsu: Problem Migrator" page with one box for the Polygon problem ID.
   On a wrong password: "Invalid email or password."

Logout is the button in the navbar: `POST /users/logout/` → `logout_view` → back to the login page.

### 1.2 Fetching a problem from Polygon

1. **What the user does:** types the Polygon problem ID (mine is `635310`) and clicks **Fetch Problem**.
   A loading overlay appears.
2. **What the browser sends:** `POST /` with only `problem_id` (form `#fetchForm`).
3. **What the backend does** (`index()`):
   1. Loads all tags from the database for the tags picker.
   2. Checks whether this Polygon ID is already in our database (`Problem.objects.filter(polygon_id=...)`).
      If it is, it prefills difficulty and tags from the database and also fetches the main solution
      from Polygon. If it is not, the solution is **not** fetched and the page asks you to migrate first.
   3. Calls `api.get_problem_info()` for time and memory limits.
   4. Calls `api.download_and_extract_package()`: lists the packages, picks the newest `standard` package
      whose state is `READY`, downloads the ZIP, finds `problem.html` inside and returns its text.
   5. `parse_problem_html()` pulls the title, legend, input format, output format and notes out of that HTML.
   6. Calls `api.get_all_test_cases()`: gets the list of tests in the testset named `tests`, then downloads
      the input and the answer of each test, one request each.
   7. Saves those tests in Redis for 30 minutes (`store_test_cases_in_redis`).
   8. Gets the checker name. `std::wcmp.cpp` becomes `wcmp`; anything that is not one of the ten standard
      checkers is shown as `custom`.
   9. Builds the slug from the title with `slugify()` and renders the page.
4. **External APIs:** Polygon only — `problem.info`, `problem.packages`, `problem.package`, `problem.tests`,
   `problem.testInput` and `problem.testAnswer` (once per test), `problem.checker`; plus
   `problem.updateWorkingCopy`, `problem.solutions` and `problem.viewSolution` if the problem is already in
   our database.
5. **Database and storage:** only reads (`problems_problem`, `problems_problemtag`). Nothing is saved to
   PostgreSQL or to cloud storage. Redis gets keys `polygon_migration_test_cases_<polygon_id>_count` and
   `..._test_<n>`.
6. **What the user sees:** the title and Polygon ID, slug, a difficulty dropdown, the tags picker, limits,
   checker type, test count, the statement sections, a table of all tests with a 50-character preview
   and a "View Full" button, and which tests are samples. The two test-case buttons are greyed out until the
   problem is in the database.

Things that surprised me here:

- The statement comes from the last **built package**, but the tests come from the **working copy**. If
  you edit the statement on Polygon and do not build a new package, the tool still shows the old one.
- Only the testset called `tests` is read.
- If downloading one test fails, that test is kept with an empty input and output and the page still
  loads (`get_all_test_cases`, `polygon_api.py:400-403`).

### 1.3 Migrating a problem to the database

1. **What the user does:** picks a difficulty, picks or types tags, and clicks
   **Create/Update problem in Database**.
2. **What the browser sends:** `POST /` with `problem_id`, `migrate_to_db=1`, `difficulty`, and one `tags`
   field per selected tag (form `#migrate-db-form`). The difficulty dropdown and the tags picker are not
   inside the form; JavaScript copies their values into hidden inputs just before submit, and blocks the
   submit if no difficulty is selected.
3. **What the backend does** (`index()`, the `if migrate_to_db:` block, inside `transaction.atomic()`):
   1. Runs the whole fetch from 1.2 again. Tests are taken from Redis if the cache is still there.
   2. Stops with an error if `difficulty` is empty.
   3. Looks for a `Problem` with this `polygon_id`. If there is one it overwrites its fields, otherwise it
      creates a new row. Saved fields: title, slug, difficulty, statement, input and output format, notes,
      time limit, memory limit, checker type and test count. Constraints and editorial are always saved empty.
   4. Tags: removes every tag from the problem, then attaches the submitted ones. A tag name that does not
      exist yet is created (`ProblemTag.objects.get_or_create`).
   5. Samples: takes the tests marked "use in statements" on Polygon and saves them as `SampleTestCase`
      rows. It matches by position: the first sample overwrites the first existing row, and so on. Extra
      old rows are not deleted.
   6. Fetches the main correct solution (the one tagged `MA`, or the first solution) to show on the page.
4. **External APIs:** everything from 1.2, plus `problem.solutions` and `problem.viewSolution` again.
5. **Database:** writes `problems_problem`, `problems_problemtag`, the `problems_problem_extra_tags` link
   table and `problems_sampletestcase`. If anything raises, the transaction is rolled back.
   Storage is not touched.
6. **What the user sees:** a blue box "Problem '<title>' created in database successfully." (or "updated").
   The page now shows the Database Problem ID (mine is `4`), the solution code, and the two test-case
   buttons become clickable.

### 1.4 Migrating test cases to the database

On the page this button is labelled **Migrate Test Description to Database**. It sits below the test table.

1. **What the user does:** clicks that button.
2. **What the browser sends:** `POST /` with `problem_id` and `migrate_test_cases_to_db=1`
   (form `#migrate-test-cases-form`).
3. **What the backend does** (`index()`, the `if migrate_test_cases_to_db:` block):
   1. Runs the whole fetch from 1.2 again.
   2. Stops with "Please migrate the problem to the database first." if the problem is not in the database.
   3. Takes the tests from Redis, or downloads them from Polygon if the cache has expired.
   4. For each test: strips trailing whitespace, **skips the test if the input or the output is empty**,
      **cuts both to the first 260 characters**, and saves a `ProblemTestCase` row with `is_sample`,
      `description` and `order`.
   5. Like samples, rows are matched by position. Existing rows are overwritten in order and new ones are
      added at the end; rows that are no longer needed are not deleted.
4. **External APIs:** the same Polygon calls as the fetch.
5. **Database:** writes `problems_problemtestcase`. Storage is not touched.
6. **What the user sees:** a green box "Test cases description migrated to database Successfully."
   The message does not say how many rows were saved.

So this step stores a *preview* of each test. The full files only exist in cloud storage.

### 1.5 Uploading test cases to cloud storage

1. **What the user does:** clicks **Upload Test Cases to Cloud Storage**.
2. **What the browser sends:** `POST /` with `problem_id` and `migrate_to_storage=1`
   (form `#migrate-storage-form`).
3. **What the backend does** (`index()`, the `if migrate_to_storage:` block, then
   `PolygonAPI.migrate_to_storage()`):
   1. Looks up the problem by Polygon ID. If it is not in the database, it returns an error. Its database
      ID becomes the folder name.
   2. Asks Polygon for the checker name, to know if there is a custom checker.
   3. `get_storage()` reads `STORAGE_PROVIDER` and builds the backend (for me, `S3Storage`).
   4. `migrate_to_storage()` takes the tests from Redis (or Polygon if expired).
   5. Deletes everything under `test_cases/<db_id>/` (`storage.empty_problem`).
   6. Uploads each test as two files (`storage.upload_test_case`). A test with an empty input or output is
      skipped, but it still uses up its number, so the file numbers follow the Polygon order.
   7. If there is a custom checker: downloads its source, compiles it with `g++`, and uploads the binary as
      `custom_checker`. If the compile fails it uploads the source as `custom_checker.cpp` instead.
   8. Only after the upload, the view runs the usual fetch from 1.2 to redraw the page.
4. **External APIs:** Polygon (`problem.checker`, `problem.viewFile` for a custom checker, and the fetch
   calls), and the storage provider. For S3 that is `ListObjectsV2`, `DeleteObjects` and one `PutObject`
   per file.
5. **Database and storage:** the database is only read. Storage is written.
6. **What the user sees:** a green box such as "10 test cases uploaded to cloud storage (S3) under
   test_cases/4/."

My problem has a custom checker (`checker.cpp`). On my machine the compile fails because `testlib.h` is not
installed, so the bucket gets `custom_checker.cpp`. The success message still says the checker "was also
compiled and uploaded"; I listed that under P1 in [ISSUES.md](ISSUES.md).

### Database vs storage, in one paragraph

"Migrate to database" saves what the website needs to *show* a problem: text, limits, tags, samples and a
260-character preview of each test. "Upload to storage" saves what the judge needs to *run* a submission:
the complete input and answer files. They are separate buttons and nothing forces them to be run together,
so the two can be out of sync.

---

## 2. External integrations

### 2.1 Polygon API

All calls are `POST https://polygon.codeforces.com/api/<method>` with form fields
(`PolygonAPI._make_request`).

| Method | Used for | Where |
|---|---|---|
| `problem.info` | time limit, memory limit | `get_problem_info` |
| `problem.packages` | list of built packages | `download_and_extract_package` |
| `problem.package` | the package ZIP that contains `problem.html` | `download_and_extract_package` |
| `problem.tests` | list of tests, which are samples, descriptions | `get_all_test_cases`, `get_test_cases` |
| `problem.testInput` | input of one test (plain text) | `get_all_test_cases` |
| `problem.testAnswer` | answer of one test (plain text) | `get_all_test_cases` |
| `problem.checker` | checker name | `index`, `get_custom_checker_info` |
| `problem.updateWorkingCopy` | refresh the working copy before reading solutions | `index` |
| `problem.solutions` | list of solutions and their tags | `index` |
| `problem.viewSolution` | source of the main solution | `index` |
| `problem.viewFile` | source of a custom checker | `fetch_custom_checker_file` |

`PolygonAPI` also has `get_statements`, `get_test_script`, `get_problem_files` and `get_file_content`
(`problem.statements`, `problem.script`, `problem.files`). Nothing calls them.

**Authentication** (`_generate_api_sig`). Every request carries four things besides the method's own
parameters:

- `apiKey` — the key from Polygon → Settings → API Keys
- `time` — the current Unix time
- `apiSig` — the signature

The signature is built like this:

1. Add `apiKey` and `time` to the parameters and sort them by name.
2. Make 6 random characters, `rand`.
3. Build the string `rand/<method>?<sorted params as a query string>#<api secret>`.
4. Take its SHA-512 hex digest.
5. `apiSig = rand + digest`.

The secret is never sent. Polygon rebuilds the same string on its side and compares the hash.
The key and secret come from `POLYGON_API_KEY` and `POLYGON_API_SECRET` in `.env`; `settings.py` refuses
to start without them.

A JSON response looks like `{"status": "OK", "result": ...}`. On `"status": "FAILED"`, `_make_request`
raises an exception with Polygon's `comment`, which ends up in the red error box on the page.

### 2.2 Cloud storage

The migration code only knows `StorageBackend` (`problems/storage.py`). It has two methods a provider must
write, `put_object(key, data)` and `delete_prefix(prefix)`. The file naming is in the base class
(`upload_test_case`, `upload_checker`, `empty_problem`), so it is the same for every provider.

`get_storage()` picks the provider from `STORAGE_PROVIDER`:

| Value | Class | Environment variables |
|---|---|---|
| `s3` | `S3Storage` | `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_STORAGE_BUCKET_NAME`, `AWS_S3_REGION_NAME` |
| `minio`, `r2` | `S3Storage` | same, plus `AWS_S3_ENDPOINT_URL` |
| `azure` | `AzureStorage` | `AZURE_STORAGE_ACCOUNT_URL`, `AZURE_TENANT_ID`, `AZURE_CLIENT_ID`, `AZURE_USERNAME`, `AZURE_PASSWORD`, `AZURE_CONTAINER_NAME` |

If a variable is missing, `get_storage()` raises `StorageConfigError` naming the missing ones, and that
text is shown on the page.

File layout:

```text
test_cases/<db_problem_id>/
    01                  input of test 1
    01.a                expected answer of test 1
    02
    02.a
    ...
    custom_checker      compiled checker (only for custom checkers)
    custom_checker.cpp  checker source, uploaded instead when the compile fails
```

- The folder is the problem's ID in **our database**, not the Polygon ID (`635310` → `test_cases/4/`).
- Test numbers are padded to two digits. From test 100 on they simply get three digits.
- The number is the test's position in the Polygon list (1, 2, 3, ...), not Polygon's `index` field.
- Every upload first deletes the whole folder, then writes the new files.

How I check an upload: open the bucket, go to `test_cases/4/`, count the files (two per test), and open
`01` and `01.a` to compare them with the first row of the test table on the page.

---

## 3. Running the tests

```bash
cd PolygonMigration
python manage.py test problems
```

`problems/tests.py` replaces Polygon and storage with fakes and drives the page through Django's test
client. It covers the storage file names and the four edge cases answered in [ISSUES.md](ISSUES.md).
