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

**Location**: `problems/views.py:214-217`, `:535`; `problems/polygon_api.py:400-403`

**Description**:
The success message is fixed text and never checks what was saved. My checker did not compile (`testlib.h` missing), only the `.cpp` got uploaded, and the page still said "compiled and uploaded".

**Impact**:
- A test with an empty answer is skipped, same green message, no count
- A test that fails to download is saved as empty and then skipped
- Problem can go live with missing tests or no checker, so wrong solutions pass

**Suggested Fix**:
Show real counts like "9 of 10 saved, test 4 skipped". Stop with an error when a test fails to download or the checker does not compile.

**Priority rationale**:
First, because the data is wrong and the user is told it is fine. P2 and P3 can at least be seen.

---

### [P2] Migrating again leaves old data behind

**Severity**: High

**Location**: `problems/views.py:426-448`, `:501-534`; `problems/polygon_api.py:668`

**Description**:
On re-migration the DB step overwrites rows by position and never deletes the extra ones. The upload deletes the whole folder first and then uploads. No confirm, no undo.

**Impact**:
- 20 → 12 tests leaves 20 rows in DB and 12 tests in storage, so site and judge disagree
- Upload failing in the middle leaves a live problem with missing tests
- Slug is rebuilt from the title each time, so fixing a typo changes the link

**Suggested Fix**:
Delete old rows and insert new ones in one transaction. Upload to a new folder and switch only when all files are there. Keep the slug fixed after first import.

**Priority rationale**:
It breaks problems that are already live, so above P3. Below P1 because it needs a second migration and the extra rows show up in admin.

---

### [P3] Page does not show which steps are done

**Severity**: Medium

**Location**: `problems/templates/problems/index.html:207`, `:247-254`, `:314`

**Description**:
Migration needs three buttons after Fetch, placed in different parts of the page. Nothing shows which ones were already run for a problem.

**Impact**:
- Test-case button is below the long table and easy to miss
- It is named "Migrate Test Description" but saves inputs and outputs
- Statement shows raw HTML tags, solution appears only after saving to DB
- To check a migration you have to open admin and the bucket yourself

**Suggested Fix**:
Add a small status box (problem saved, test rows, files in storage). Rename the buttons and keep them together.

**Priority rationale**:
Everyone faces it on every migration, so it is in the top 3. Third because it does not break data by itself.

---

## Code Issues

### [C1] One 460-line view does everything

**Severity**: High

**Location**: `problems/views.py:89-553` (`index()`)

**Description**:
All four buttons post to `index()` and it branches on hidden form fields. Fetch, DB save and upload are all in one `try` block, and the fetch runs again on every click.

**Impact**:
- Changing one button can break another
- No action can be tested alone
- Copied code: solution fetch twice (`:156-184`, `:454-480`), "read cache or download" four times
- Validation is plain `raise Exception` (`:321`, `:487`)

**Suggested Fix**:
One URL and small view per action, with the work in separate functions (fetch, save problem, save tests, upload). Use a Django form for validation.

**Priority rationale**:
First, because every other fix has to be made inside this function.

---

### [C2] `PolygonAPI` does too many jobs and hides errors

**Severity**: High

**Location**: `problems/polygon_api.py:96`, `:188`, `:311-312`, `:400-403`, `:696`, `:741`

**Description**:
One class is the Polygon client, the Redis cache, the C++ compiler and the upload. Some methods raise on failure, others just return an empty list or `None`.

**Impact**:
- Caller can't tell "no tests" from "Polygon was down" (the reason for P1)
- No timeout on `requests.post`, a slow Polygon call hangs the page
- Cache-clear looks for `oj_dev_with_redis_storage_test_cases_*` but keys are `polygon_migration_test_cases_*`, so it deletes nothing
- Redis connection code pasted four times, four methods never called

**Suggested Fix**:
Split into a Polygon client (with timeout, always raises), a cache class and a checker builder. Storage is already separate in `problems/storage.py`.

**Priority rationale**:
It causes P1 and blocks testing. Second because it is easier to split once C1 is done.

---

### [C3] Test cases have no fixed ID, same data stored twice

**Severity**: High

**Location**: `problems/models.py:58`, `:73`, `:104`, `:133-137`; `problems/views.py:501-534`

**Description**:
A test row is matched only by position. `order` is not unique and Polygon's test number is not saved. Samples live in `SampleTestCase` and also in `is_sample`, and `test_case_count` is a separate number.

**Impact**:
- After 20 → 12, `test_case_count` said 12 but there were 20 rows
- Polygon test 3 was `order = 2` in DB and file `03` in storage
- `input` / `output` hold 260 chars and nothing marks them as cut
- Slug is unique but built from a non-unique title (Q3)

**Suggested Fix**:
Save Polygon's test number and make it unique per problem. Keep samples in one place, count the rows instead of storing a number, rename the cut columns to `input_preview` / `output_preview`.

**Priority rationale**:
It is the real cause of P2. Third because it needs a DB migration, safer after C1 and C2.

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
