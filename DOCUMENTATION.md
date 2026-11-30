# Functionality Documentation

This tool is for staff users. It copies a problem from Polygon into our PostgreSQL database and uploads its test files to cloud storage (I use AWS S3). This document is for the code in this repo, after my storage changes. Setup steps are in [README.md](README.md).

One thing to know before reading: the whole tool is one page. Every button sends a POST to `/` and all of them are handled by `index()` in `problems/views.py`. The page is `problems/templates/problems/index.html`. Each form has a hidden field, and that is how `index()` knows which button was pressed.

File paths here are relative to the `PolygonMigration/` folder.

## 1. User Flows

### Flow 1: User login

**What the user does**: Opens `/`, gets redirected to `/users/login/`, enters email and password and clicks **Login**.

**What the frontend sends**: `POST /users/login/` with `email`, `password` and the CSRF token. The form is in `users/templates/users/login.html`.

**What the backend does (in order)**: This is `login_view()` in `users/views.py`.
1. If somebody is already logged in, it logs them out first.
2. It calls Django's `authenticate()`. That goes to `EmailBackend` in `users/backends.py`, which finds the user by email and checks the password.
3. If the user is not found or the password is wrong, the message is "Invalid email or password."
4. If the user is not staff, the message is "You do not have staff access."
5. Otherwise it calls `login()` and redirects to `/`.

**External APIs called**: None.

**Database / storage read or written**: Reads the user from `users_user`. On success it writes a session row in `django_session` and updates `last_login`. The session stays for one day (`SESSION_COOKIE_AGE` in `settings.py`).

**What the user sees**: The main page "Hatsu: Problem Migrator" with a box for the Polygon problem ID. If login fails, the same login page with a red message.

Also good to know: `index()` has `user_passes_test` on it, so anyone who is not a logged in staff user is sent to `/users/login/`. The **Logout** button posts to `/users/logout/` and goes back to the login page.

---

### Flow 2: Fetching a problem from Polygon

**What the user does**: Types a Polygon problem ID (mine is `635310`) and clicks **Fetch Problem**.

**What the frontend sends**: `POST /` from the form `fetchForm` with `problem_id` and the CSRF token. JavaScript shows a loading overlay before sending.

**What the backend does (in order)**: `index()` does the work, using the `PolygonAPI` class from `problems/polygon_api.py`.
1. Loads all tags from the database for the tag picker.
2. Checks if a `Problem` with this `polygon_id` is already saved. If yes, the page uses its saved difficulty and tags, and the main solution is fetched from Polygon.
3. Gets the time limit and memory limit with `get_problem_info()`.
4. `download_and_extract_package()` picks the latest standard package that is READY, downloads the zip and reads `problem.html` from it.
5. `parse_problem_html()` picks the title, legend, input format, output format and notes from that HTML.
6. `get_all_test_cases()` gets the test list from the testset `tests` and then downloads the input and answer of each test, one by one. This is the slow part.
7. `store_test_cases_in_redis()` keeps these tests in Redis for 30 minutes, so the next buttons don't download again.
8. Gets the checker name. A standard one like `std::wcmp.cpp` becomes `wcmp`. Anything not in the known list becomes `custom`.
9. Counts the tests and renders the page.

**External APIs called**: Polygon: `problem.info` (two times), `problem.packages`, `problem.package`, `problem.tests` (two times), `problem.testInput` and `problem.testAnswer` (once for each test), `problem.checker` (two times). If the problem is already in the database, also `problem.updateWorkingCopy`, `problem.solutions` and `problem.viewSolution`.

**Database / storage read or written**: Only reads `problems_problem` and `problems_problemtag`. Nothing is written to the database or storage here. The fetched tests go to Redis.

**What the user sees**: Title, slug, limits, checker, test count, the statement parts and a table of all tests (first 50 characters, with a **View Full** button for long ones). If the problem is not in the database yet, the page says "Please migrate to database first." and the two test buttons are disabled. If something fails, a red box says "Migration failed and all changes have been rolled back. Reason: ...".

Two things I noticed here: the statement comes from the built package but the tests come from the working copy, so after editing the statement you need to build a new package. And if one test fails to download, it is kept as an empty test and the page still loads.

---

### Flow 3: Migrating a problem to the database

**What the user does**: After fetch, selects a difficulty, adds tags, and clicks **Create/Update problem in Database**.

**What the frontend sends**: `POST /` from the form `migrate-db-form` with `problem_id`, `migrate_to_db=1`, `difficulty` and one `tags` field per selected tag. JavaScript copies the dropdown value and the tags into hidden fields, and it blocks the submit if no difficulty is selected.

**What the backend does (in order)**: Still `index()`, and everything is inside one `transaction.atomic()` block.
1. Runs the same fetch as Flow 2. The only difference is that tests are taken from Redis if they are still there.
2. If `difficulty` is empty, it stops with "Please select a difficulty level before migrating to database."
3. Looks for a `Problem` with the same `polygon_id`. If found it **updates** that row, if not it **creates** a new one. The slug is made from the title with `slugify()`.
4. Removes all tags of the problem and adds the selected ones again. A tag that doesn't exist is created.
5. Takes the tests marked as sample on Polygon and saves them as `SampleTestCase` rows. Existing rows are overwritten by position and new ones are added. Old extra rows are not deleted.
6. Fetches the main solution from Polygon so the page can show it.

**External APIs called**: Polygon, same as Flow 2 but without the per-test calls when the tests are in Redis. Plus `problem.solutions` and `problem.viewSolution` one more time.

**Database / storage read or written**: Writes `problems_problem` (title, slug, difficulty, statement, input and output format, notes, limits, checker type, test count). Constraints and editorial are always saved empty. Also writes `problems_problemtag`, the problem-tag link table and `problems_sampletestcase`. Nothing in storage.

**What the user sees**: A blue box: "Problem '<title>' created in database successfully." or "... updated in database successfully." The page now shows the Database Problem ID (mine is `4`), the solution code appears and the two test buttons get enabled. If a **different** problem already has the same title, the slug clashes, a red box shows the database error and nothing is saved.

---

### Flow 4: Migrating test cases to the database

**What the user does**: Clicks **Migrate Test Description to Database**. It is below the test table, and disabled until Flow 3 is done.

**What the frontend sends**: `POST /` from the form `migrate-test-cases-form` with `problem_id` and `migrate_test_cases_to_db=1`.

**What the backend does (in order)**: `index()` again, in the same transaction block.
1. Runs the same fetch as Flow 2 (tests from Redis if present).
2. Finds the `Problem` by `polygon_id`. If it is missing, it stops with "Please migrate the problem to the database first."
3. Takes the tests from Redis, or from Polygon if Redis has none.
4. For each test: removes whitespace at the end of input and output, skips the test if either one is empty, and cuts both to the first 260 characters.
5. Saves each test as a `ProblemTestCase` row with input, output, sample flag, description and order. Existing rows are overwritten by position and new ones are added. Old rows are never deleted.

**External APIs called**: Polygon, same as Flow 2 (no per-test calls when the tests are in Redis).

**Database / storage read or written**: Reads `problems_problem`, writes `problems_problemtestcase`. Nothing in storage.

**What the user sees**: A green box: "Test cases description migrated to database Successfully." The rows can be seen in the admin at `/admin/`.

So this step saves only a short preview of each test. The full files are in storage (Flow 5).

---

### Flow 5: Uploading test cases to cloud storage

**What the user does**: Clicks **Upload Test Cases to Cloud Storage**. Also disabled until Flow 3 is done.

**What the frontend sends**: `POST /` from the form `migrate-storage-form` with `problem_id` and `migrate_to_storage=1`.

**What the backend does (in order)**: `index()` first, and then `PolygonAPI.migrate_to_storage()` does the upload.
1. Checks that the problem is in the database. If not, it returns an error right away. We need the database ID because the storage folder is named with it.
2. Asks Polygon for the checker name, to know if the problem has a custom checker.
3. `get_storage()` in `problems/storage.py` creates the storage object for the provider set in `.env`.
4. Takes the tests from Redis, or from Polygon if Redis has none.
5. Deletes everything under `test_cases/{database id}/`.
6. Uploads every test that has both input and output, as two files. A test with an empty input or output is skipped.
7. `upload_custom_checker()`: if the problem has a custom checker, it downloads the source, compiles it with `g++` and uploads the binary. If the compile fails, it uploads the source as `custom_checker.cpp`.
8. After the upload it runs the same fetch as Flow 2 to draw the page again.

**External APIs called**: Polygon: `problem.checker`, `problem.viewFile` (only for a custom checker), and the same calls as Flow 2. And the storage provider: for S3 that is `list_objects_v2`, `delete_objects` and one `put_object` per file.

**Database / storage read or written**: Reads `problems_problem` to get the ID. Writes nothing in the database. Deletes and writes files under `test_cases/{database id}/` in storage.

**What the user sees**: A green box with the count, like "10 test cases uploaded to cloud storage (S3) under test_cases/4/." If the problem has a custom checker, one more line about it. On failure, a red box with the reason.

My problem has a custom checker. On my machine the compile fails because `testlib.h` is not installed, so my bucket has `custom_checker.cpp`. The message still says it was compiled, I wrote about that in `ISSUES.md` (P1).

**Why both database and storage?** The database has what the website needs to show a problem: statement, limits, tags, samples and a short preview of the tests. Storage has the complete input and answer files, which is what the judge needs to run a submission.

---

## 2. External Integrations

### 2.1 Polygon API

Almost every call goes through `PolygonAPI._make_request()` in `problems/polygon_api.py`. The one exception is the package download (`problem.package`), which calls `requests.post` directly inside `download_and_extract_package()`. Each call is a `POST` to `https://polygon.codeforces.com/api/{method}`.

**Endpoints used**:

| Endpoint | What we get | Used in |
|---|---|---|
| `problem.info` | Time and memory limit | Flows 2 to 5 |
| `problem.packages` | List of built packages | Flows 2 to 5 |
| `problem.package` | The package zip, `problem.html` is inside it | Flows 2 to 5 |
| `problem.tests` | Test list with index, sample flag and description | Flows 2 to 5 |
| `problem.testInput`, `problem.testAnswer` | Input and answer of one test | Flow 2, and Flows 3 to 5 if Redis is empty |
| `problem.checker` | Checker name | Flows 2 to 5 |
| `problem.updateWorkingCopy` | Nothing, it refreshes the working copy on Polygon | Flows 2 to 5, only if the problem is in the database |
| `problem.solutions`, `problem.viewSolution` | Solution list and code of the main solution | Same as above, and Flow 3 |
| `problem.viewFile` | Source of the custom checker | Flow 5 |

**How requests are authenticated**: `_generate_api_sig()` signs every request using the key and secret from `.env` (`POLYGON_API_KEY`, `POLYGON_API_SECRET`).
1. Add `apiKey` and `time` (current Unix time) to the request parameters.
2. Sort all parameters by name and join them like `name=value&name=value`.
3. Make 6 random characters, call it `rand`.
4. Build the text `rand/method?parameters#secret` and hash it with SHA-512.
5. Send `apiSig = rand + hash` along with `apiKey`, `time` and the other parameters.

Polygon makes the same hash on its side and compares, so the secret itself is never sent. If Polygon replies with `status: FAILED`, the code raises an error with Polygon's comment and the page shows it in the red box.

### 2.2 Cloud storage

The code is in `problems/storage.py`. `StorageBackend` is the common interface. `S3Storage` and `AzureStorage` are the two providers. A provider only has to write two methods, `put_object()` and `delete_prefix()`.

**How the provider is chosen**: `settings.py` reads `STORAGE_PROVIDER` from `.env` (default is `s3`). Then `get_storage()` returns `S3Storage` for `s3`, `minio` and `r2`, and `AzureStorage` for `azure`. Any other value raises an error. S3 reads the `AWS_*` variables and Azure reads the `AZURE_*` ones. If a variable is missing, the error names it.

**How files are named and organized**: The folder is the **database** problem ID, not the Polygon ID. `NN` is the position of the test in Polygon's list, in two digits.

```
test_cases/4/01                 input of test 1
test_cases/4/01.a               expected output of test 1
test_cases/4/02, 02.a, ...
test_cases/4/custom_checker     only for a custom checker (.cpp if it did not compile)
```

The names are built in one place only, in `StorageBackend`, so every provider has the same layout. Every upload deletes the folder first and then writes the new files.

I tested S3 with a real bucket. I don't have an Azure account, so `AzureStorage` is not tested against a real one.

### 2.3 Redis

I added this part because Flows 2 to 5 don't make sense without it. Fetched tests are kept in Redis for 30 minutes under `polygon_migration_test_cases_{polygon id}_count` and `..._test_{n}`. Fetch always writes them. The three migrate buttons read them first and go back to Polygon only if they are missing. Any error in `index()` removes them for that problem. If Redis is down, the code just logs it and fetches from Polygon every time.

## 3. Tests

```bash
cd PolygonMigration
python manage.py test problems
```

`problems/tests.py` uses a fake Polygon and a fake storage. It checks the file names in storage and the four edge cases answered in `ISSUES.md`.
