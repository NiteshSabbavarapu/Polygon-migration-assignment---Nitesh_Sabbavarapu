# Issues Analysis

## Summary

| Type | Critical | High | Medium | Low | Total |
|------|----------|------|--------|-----|-------|
| Product Issues | 1 | 1 | 1 | 0 | 3 |
| Code Issues | 0 | 3 | 0 | 0 | 3 |

---

## Product Issues

### [P1] Page says "success" even when something was not migrated

**Severity**: Critical

**Location**: The green Success box. Code: `problems/views.py:214-217`, `:535`, `problems/polygon_api.py:400-403`.

**Problem**: The success message is fixed text, it does not check what was really saved. My problem has a custom checker. On my machine the checker never compiled because `testlib.h` was missing, so only the `.cpp` file was uploaded. The page still said the checker "was also compiled and uploaded". Same thing with tests: a test with an empty answer is skipped, and a test that fails to download is saved as empty and then skipped. The message stays green with no count.

**Impact**: The user thinks the migration is complete, but a test or the checker is missing. A wrong solution can pass on the judge.

**Recommended improvement**: Show real numbers, like "9 of 10 saved, test 4 skipped" or "checker did not compile". If a test fails to download, stop and show an error instead of saving it as empty.

**Priority rationale**: First, because the data is wrong and the user is told it is fine. In P2 and P3 the user can see the problem. Here he cannot.

---

### [P2] Migrating a problem again leaves old data behind

**Severity**: High

**Location**: "Migrate Test Description to Database" and the upload button. Code: `problems/views.py:501-534`, `:426-448`, `problems/polygon_api.py:668`.

**Problem**: On a second migration, the database step only overwrites existing rows one by one and never deletes the extra ones. The upload does the opposite, it deletes the whole folder and uploads again. In my test a problem went from 20 tests to 12. The database still had 20 rows and storage had 12. There is no confirm before the folder is deleted.

**Impact**: The website and the judge show different tests for the same problem. If the upload fails in the middle, a live problem is left with missing tests.

**Recommended improvement**: Delete the old rows and insert the new ones in one transaction. Upload to a new folder and switch only when all files are there. Show what will change before overwriting.

**Priority rationale**: It breaks problems that are already live, so it is above P3. It is below P1 because it needs a second migration and the extra rows can be seen in admin.

---

### [P3] Page does not show which steps are done

**Severity**: Medium

**Location**: Main page after Fetch, `problems/templates/problems/index.html:247-254`, `:314`.

**Problem**: A full migration needs three buttons after Fetch, and they are in different parts of the page. The test-case button is below the long test table. Its name is "Migrate Test Description to Database" but it saves inputs and outputs. The page never shows which steps were already run for a problem. Also the statement is shown with raw HTML tags, and the solution is shown only after the problem is saved.

**Impact**: A step gets missed and nobody knows. To check, you have to open admin and the bucket yourself.

**Recommended improvement**: Show a small status box: problem saved or not, how many test rows, how many files in storage. Give the buttons clear names and keep them together.

**Priority rationale**: Every user faces this on every migration, so it is in the top 3. It is third because it does not break data, it only makes mistakes easier.

---

## Code Issues

### [C1] One function is doing everything

**Severity**: High

**Location**: `problems/views.py:89-553`, `problems/urls.py:7`. Copies at `views.py:233`, `:411`, `:490` and `problems/polygon_api.py:648`.

**Problem**: The whole app is one view of around 460 lines on one URL. It checks hidden form fields to know which button was pressed, then does fetch, save problem, tags, samples, test cases and upload in one big `try` block. Because nothing is separated, code is copied. The "get tests from Redis or Polygon" block is there four times and the solution lookup two times (`:156-184`, `:454-480`). Every click also runs the full fetch again. There is no Django form, validation is just `raise Exception`.

**Impact**: To change one button you must read all of them, and a fix in one copy is easy to miss in the others. One action cannot be tested alone.

**Recommended improvement**: One URL and one small view for each action. Move the real work into simple functions like `save_problem` and `save_test_cases`, and test those.

**Priority rationale**: First, because it makes every other fix harder. C2 and C3 can be fixed in one place, but with this view it is hard to find that place.

---

### [C2] `PolygonAPI` is many things in one class and it hides errors

**Severity**: High

**Location**: `problems/polygon_api.py`, mainly `:96`, `:188`, `:311-312`, `:400-403`, `:696`, `:741`.

**Problem**: This one class is the Polygon client, the Redis cache, the C++ compiler and the storage upload.

- Errors are not handled the same way. Some methods raise, some return an empty list or `None`. So the caller cannot know if there are no tests or if Polygon was down.
- No timeout on `requests.post` (`:96`, `:188`). If Polygon does not answer, the request hangs.
- Redis connection code is pasted four times.
- `delete_problem_test_case_cache` looks for the prefix `oj_dev_with_redis_storage_test_cases_` (`:696`), but the app writes `polygon_migration_test_cases_` (`:741`). So it never deletes anything.
- Four methods are never called.

**Impact**: You cannot change or test one job without the others. Failures become empty data, which is the reason for P1.

**Recommended improvement**: Split into a `PolygonClient` with a timeout that always raises on failure, a `TestCaseCache`, and a separate checker builder. Storage is already separated in `problems/storage.py`.

**Priority rationale**: It is the cause of P1 and the biggest file. It is second because it is easier to split after the view in C1 is broken up.

---

### [C3] Test cases have no fixed ID and the same data is stored twice

**Severity**: High

**Location**: `problems/models.py:58`, `:73`, `:104`, `:133-137`, `problems/views.py:501-534`.

**Problem**: The models do not protect the data.

- A test row has no identity. `order` is not unique and Polygon's test number is not stored, so rows are matched by position only.
- Samples are stored in two places, the `SampleTestCase` table and the `is_sample` flag. Nothing keeps them the same.
- `test_case_count` is a separate number. In my Q2 test it was 12 but the rows were 20.
- `input` and `output` hold only 260 characters and nothing says they are cut.
- `slug` is unique but made from the title, which is not unique (Q3).

**Impact**: The count, the rows and the samples can all say different things. Test 3 on Polygon was `order = 2` in the database and file `03` in storage.

**Recommended improvement**: Save Polygon's test number and make it unique per problem. Keep samples in one place and compute the count from the rows. Rename the cut columns to `input_preview` and `output_preview`.

**Priority rationale**: It is the real cause of P2. It is third because it needs a database migration and cleanup of old rows, which is safer after C1 and C2.

---

## Edge Case Analysis

I did not create extra problems on Polygon for these. I tested them with a fake Polygon client in
`problems/tests.py`, where the view and the database are real. Where I only read the code, I say so.

### Q1

> A Polygon problem has 0 sample test cases but 15 regular test cases. What happens when you migrate this problem?

Tested with a fake problem that has 15 tests and none marked as sample (`test_q1_no_samples`). Fetch showed all 15 as "Sample: No" with no warning. The DB step said "created successfully" and saved 0 samples, because the sample list is empty and the loop just does nothing (`views.py:424`). The test step saved 15 rows, all with `is_sample = False`, and the upload wrote 30 files. So everything "works". Students just get no examples and nobody is told.

Not tested, from reading the code: if the problem had samples before and they were removed, the old sample rows stay in the DB (same reason as Q2).

### Q2

> A problem is migrated with 20 test cases. Later, the problem setter removes 8 test cases on Polygon (now 12 remain). The problem is re-migrated. What happens?

Tested with a fake problem with 20 tests (`test_q2_tests_removed_on_polygon`). Ran all three buttons, cut it to 12 tests, ran all three again. `test_case_count` went 20 → 12 and storage went 40 → 24 files, but the DB still had all 20 rows. The test step overwrites rows 1-12 by position and never deletes anything (`views.py:501-534`), and it still says success. Row 20 still has the input of the removed test 20. Samples do the same thing: 3 samples cut to 1 still left 3 rows (`test_q2_samples_removed_on_polygon`).

So the count says 12, the table has 20 and storage has 12.

Not tested, from reading the code: the buttons use the Redis copy if it is under 30 minutes old. If someone clicks a migrate button without clicking Fetch first, the old 20 tests are used, while `test_case_count` is read live and becomes 12 (`views.py:293`).

### Q3

> Two different Polygon problems have the exact same title: "Two Sum". You migrate the first one successfully. Then you try to migrate the second one. What happens?

Tested with two fake problems, different Polygon IDs, both titled "Two Sum" (`test_q3_same_title`). The first one migrated fine. For the second, the DB step failed with a raw error: `duplicate key value violates unique constraint "problems_problem_slug_key"` (`IntegrityError`, `views.py:353`). The view only looks for an existing problem by Polygon ID (`views.py:325`), finds nothing, and tries to create a new row with the slug `two-sum`, which the first problem already has. The slug comes from the title and must be unique, and the tool never adds a suffix.

Nothing is saved and the first problem is not touched. The second one can't be migrated at all until someone renames one of them on Polygon, because the slug can't be edited on the page.

### Q4

> When test cases are saved to the database via "Migrate Test Cases to DB", some data is intentionally discarded. What data is lost? Why might this cause problems?

On the page this button is called "Migrate Test Description to Database". Tested with a fake problem with three tests: one with a 3,890-character input, one with an empty answer, one normal (`test_q4_what_the_test_case_step_drops`). Storage got the full 3,890 characters, the DB row has exactly 260 and is cut in the middle of a number. The test with the empty answer got no row at all. Page said success.

Lost: everything after 260 chars of input and output (`views.py:511-512`), trailing whitespace and the last newline (`.rstrip()`), tests with empty input or output are skipped completely, and the original Polygon test number (in my test, Polygon test 3 became `order = 2` in the DB but file `03` in storage). From reading the code, the `manual` flag is also dropped and groups/points are never fetched.

Rows look complete and nothing marks them as cut, so anything that reads tests from the DB (display, re-judge, export) gets broken data without knowing. The DB also can't be used to rebuild or check storage. And a test with an empty expected output is a valid test, so skipping it changes what the problem checks.

---

## Notes

- **Security (outside the top three):** tag names go into the page's JavaScript without escaping (`index.html:365-366` uses `|safe`, `:575` uses `innerHTML`), so a staff user could create a tag that runs code in other staff users' browsers. Fix: `json_script` and `textContent`. I left it out of the top three because everyone using this tool is trusted staff.
- **Setup:** the app won't start without Polygon keys, not even for `migrate` (`settings.py:127-128`). And `.env` is only read from `PolygonMigration/`, not from the repo root.
- **Checker:** my problem has a custom checker, but the compile needs `testlib.h`, which is not in the repo or the setup steps. I never saw a successful compile.
- **Leftovers:** unused imports in `views.py`, a `new_tag` field the page never sends, four methods in `polygon_api.py` that nothing calls, Flask in `requirement.txt`.
- **What I changed in the code:** storage is behind `StorageBackend` with S3 and Azure backends, removed the call to `api.delete_azure_blob()` (the method never existed), the upload message shows the real count, renamed the "Azure" wording, added migration `0002`, the `READY` package filter, `docker-compose.yml` and tests.
- **Limits:** I tested S3 against a real bucket. I have no Azure account, so the Azure backend is not tested against a real one.
