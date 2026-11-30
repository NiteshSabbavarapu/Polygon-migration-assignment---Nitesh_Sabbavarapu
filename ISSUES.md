# Issues Analysis

I ran the full flow on my own Polygon problem (ID `635310`, database ID `4`), read the backend, and wrote
tests in `problems/tests.py` that drive the page with a fake Polygon and a fake storage.

Each claim is marked with where it comes from:
**[run]** seen in my own run or log, **[test]** shown by a test in `problems/tests.py`,
**[code]** read from the code and not reproduced.

File paths are relative to `PolygonMigration/`. Line numbers are for the code on this branch.

## Summary

| Type | Critical | High | Medium | Low | Total |
|------|----------|------|--------|-----|-------|
| Product Issues | 1 | 1 | 1 | 0 | 3 |
| Code Issues | 0 | 3 | 0 | 0 | 3 |

---

## Product Issues

### [P1] The page says "success" even when data was dropped

**Severity**: Critical

**Location**: `problems/views.py:214-217`, `:509`, `:535`; `problems/polygon_api.py:311-312`, `:400-403`,
`:598-607`, `:674-677`

**Description**:
The success messages are fixed text. They do not look at what really happened. My problem has a custom
checker and the compile failed every time on my machine (`testlib.h` not found, four times in my log), so
only the `.cpp` source was uploaded. The page still said the checker "was also compiled and uploaded"
**[run]**.

**Impact**:
- A test with an empty answer is skipped in the database step and in the upload, with the same green
  message and no count **[test]**
- A failed test download is saved as an empty test and then skipped; a failed `problem.tests` call gives
  0 tests **[code]**
- Inputs are cut to 260 characters but the page says "migrated Successfully" **[test]**
- A problem can go live with missing tests or no working checker, so wrong solutions get accepted

**Suggested Fix**:
Build the message from real numbers ("9 of 10 saved, skipped #4", "checker compile failed, source
uploaded"). Stop on a failed download instead of saving an empty test. Ask before continuing on 0 tests,
a skipped test or a failed checker. After upload, count the files in the folder before saying success.

**Priority rationale**:
The tool exists to move a problem without losing anything. If its own result cannot be trusted, every
migration has to be checked by hand. It is first because it is silent: P2 and P3 leave traces or cost
time, this one gives wrong judging results and nobody notices.

---

### [P2] Re-migration leaves the database and storage disagreeing

**Severity**: High

**Location**: `problems/views.py:269`, `:426-448`, `:501-534`; `problems/polygon_api.py:668`

**Description**:
The database steps overwrite rows by position and never delete the extra ones. The upload does the
opposite: it deletes the whole folder first, then writes the new files. There is no preview, no confirm
and no undo.

**Impact**:
- 20 → 12 tests leaves 20 rows in the database and 24 files in storage, so site and judge disagree
  **[test]**. Samples behave the same **[test]**
- An upload that fails half-way leaves a live problem with some or none of its tests **[code]**
- The slug is rebuilt from the title each time, so fixing a typo changes the problem's URL **[code]**
- The three buttons are independent; nothing shows that one of them is out of date **[code]**

**Suggested Fix**:
Replace test and sample rows in one transaction (delete old, insert new). Upload to a new folder and
switch only when every file is there. Show what will change and ask to confirm. Keep the slug fixed after
the first import. Offer one "Migrate everything" action.

**Priority rationale**:
This damages problems that are already live, so it is above P3. It is below P1 because it needs a second
migration to happen and leaves visible traces (extra rows in admin), while P1 can happen on the first
run and leaves none.

---

### [P3] The page does not show the state of a problem or the next step

**Severity**: Medium

**Location**: `problems/templates/problems/index.html:207-231`, `:236-256`, `:308-316`, `:337`, `:423`;
`problems/views.py:149-184`, `:542`

**Description**:
Four buttons must be used in order but are spread over the page, and their names do not match what they
do ("Migrate Test Description to Database" saves cut inputs and outputs, not descriptions). The page
never shows what is already done for a problem **[run]**.

**Impact**:
- I missed the test-case button on my first run; it sits below the long test table **[run]**
- The statement is shown as escaped HTML tags, so it cannot really be reviewed **[run]**
- The solution only appears after the problem is in the database **[run]**
- Every click reloads everything from Polygon behind a spinner **[run]**
- Errors are raw exception text, and "all changes have been rolled back" is not true for files already
  in storage **[test]**

**Suggested Fix**:
A numbered checklist at the top with a state per step (not done / done at 14:02 / out of date). Rename
the buttons and keep them together. Render the statement as safe HTML with MathJax. Show the solution at
fetch time. Turn known failures into plain messages.

**Priority rationale**:
It slows people down and causes mistakes, but someone who knows the tool can work around it and it does
not damage data by itself, so it is third. It is still in the top three because it affects every use of
the tool, not only special cases.

---

## Code Issues

### [C1] One 460-line view does everything

**Severity**: High

**Location**: `problems/views.py:89-553` (`index()`), `problems/urls.py`

**Description**:
There is one URL and one view. `index()` branches on hidden form fields and mixes HTTP handling, Polygon
calls, HTML parsing, database writes, storage upload and template context in one `try` block. The fetch
runs on every click, also when the user only wants to upload.

**Impact**:
- Changing one button can break another; the branches share local variables and `context`
- No action can be unit tested alone
- Copied code: fetch-solution twice (`:156-184`, `:454-480`), "read cache or download" four times
  (`:233`, `:411`, `:490`, `polygon_api.py:648`)
- Validation is `raise Exception` (`:321`, `:487`) caught by one generic handler (`:538`)
- The upload runs before the fetch (`:189`); if the fetch then fails the page says "rolled back" although
  the files were already replaced

**Suggested Fix**:
One URL and small view per action. Move the work into plain functions in `services.py` that return a
result with counts and warnings. Use a Django `Form` for difficulty and tags. Use a few exception classes
with a clear message for each.

**Priority rationale**:
Almost every other fix in this document has to be made inside `index()`. Until it is split, each fix is
risky and cannot be tested alone, so it comes first.

---

### [C2] `PolygonAPI` does five jobs and hides its failures

**Severity**: High

**Location**: `problems/polygon_api.py`: `:96`, `:188`, `:289-290`, `:311-312`, `:327-328`, `:349-350`,
`:400-403`, `:492-569`, `:632-687`, `:696` vs `:741`

**Description**:
The class is the Polygon HTTP client, the ZIP reader, the Redis cache, the `g++` compiler wrapper and
the storage upload loop. Every method handles errors differently: some raise, some return `[]`, `{}` or
`None`, and two return an English error sentence as if it were file content.

**Impact**:
- A caller cannot tell "no tests" from "Polygon was down" (the code side of P1)
- The Redis connection is built by hand four times (`:703`, `:732`, `:779`, `:831`)
- `delete_problem_test_case_cache` scans for `oj_dev_with_redis_storage_test_cases_*` but the app writes
  `polygon_migration_test_cases_*`, so it never deletes anything **[code]**
- `requests.post` has no timeout (`:96`, `:188`); four methods are never called
- Nothing can be tested without network, Redis and a compiler

**Suggested Fix**:
Split into `PolygonClient` (HTTP and signing, with a timeout, always raises `PolygonError`),
`TestCaseCache` (one connection, one key scheme), `checker.py`, and an upload function that takes tests
and a `StorageBackend`. I already made that last boundary for storage in this branch. Delete dead methods.

**Priority rationale**:
It is the reason P1 exists and the reason the app had no tests. It is second because splitting C1 first
gives the new pieces a clear place to be called from.

---

### [C3] No stable identity for a test case, and the same fact stored twice

**Severity**: High

**Location**: `problems/models.py:56-58`, `:73`, `:91-104`, `:118-137`; `problems/views.py:269`,
`:426-448`, `:501-534`

**Description**:
A test row is identified only by its position. `order` is not unique and Polygon's test index is not
stored, so re-migration can only "overwrite the first N rows". Samples live in `SampleTestCase` and also
in `ProblemTestCase.is_sample`. `test_case_count` is a separate number next to the real rows.

**Impact**:
- Numbers do not line up: Polygon test 3 became `order = 2` in the database and file `03` in storage
  **[test]**
- After 20 → 12, `test_case_count` said 12 while there were 20 rows **[test]**
- `input` / `output` hold a 260-character cut and nothing marks it
- `slug` is unique but built from a non-unique title (Q3)
- Nothing records which Polygon revision was migrated or when, so the page cannot show state (P3)
- `notes` and `genie_chat` were in the model without a migration; a fresh database broke until I added
  `0002`

**Suggested Fix**:
Store Polygon's test index with a unique constraint on `(problem, polygon_index)` and use it for the file
name too. Keep samples in one place. Replace `test_case_count` with a count query. Rename the cut fields
to `input_preview` / `output_preview` and store size and checksum. Add `polygon_revision` and
`migrated_at`. Add `makemigrations --check` to CI.

**Priority rationale**:
It is the root of P2, so it belongs in the top three. It is third because it needs a schema migration and
a fix for existing rows, which is safer once C1 and C2 give small, tested functions that write these
tables.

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
