# Issues Analysis

## Summary

| Type | Critical | High | Medium | Low | Total |
|------|----------|------|--------|-----|-------|
| Product Issues | 1 | 1 | 1 | 0 | 3 |
| Code Issues | 0 | 3 | 0 | 0 | 3 |

---

## Product Issues

### [P1] The page says "success" even when some data was not migrated

**Severity**: Critical

**Location**: `problems/views.py:214-217`, `:535`; `problems/polygon_api.py:400-403`

**Description**:
The success message is always the same text. It does not check what actually got saved. I saw this with my own problem. It has a custom checker, and the checker failed to compile on my machine every time because `testlib.h` was missing. The tool uploaded only the `.cpp` file, but the page still told me the checker "was also compiled and uploaded".

**Impact**:
- If a test has an empty answer, it is skipped in the database and in the upload. The page shows the same green message and no count.
- If Polygon fails while downloading one test, that test is saved as empty and then skipped.
- The inputs are cut to 260 characters, but the message still says "migrated Successfully".
- So a problem can go live with missing tests or a broken checker, and wrong solutions will pass.

**Suggested Fix**:
Show real numbers in the message, like "9 of 10 saved, test 4 skipped" or "checker did not compile". If a test fails to download, stop with an error. If there are 0 tests or a skipped test, ask the user before continuing.

**Priority rationale**:
The tool has one job, which is to move a problem without losing anything. If I cannot trust the success message, I have to check every migration by hand. I put it first because nobody notices it until a student gets a wrong verdict.

---

### [P2] Migrating the same problem again leaves old data behind

**Severity**: High

**Location**: `problems/views.py:426-448`, `:501-534`; `problems/polygon_api.py:668`

**Description**:
When a problem is migrated a second time, the database step only overwrites the existing rows one by one. It never deletes the extra rows. The upload works the other way: it deletes the whole folder first and then uploads again. The user is not asked to confirm and cannot undo it.

**Impact**:
- If a problem goes from 20 tests to 12, the database still has 20 rows but storage has 12 tests. The website and the judge now show different things.
- Old samples stay in the database the same way.
- If the upload fails in the middle, a live problem is left with only some of its tests, or none.
- The slug is made from the title every time, so fixing a typo in the title changes the problem's link.

**Suggested Fix**:
On re-migration, delete the old test and sample rows and insert the new ones in one transaction. Upload the new files to a separate folder and switch to it only after everything is uploaded. Show the user what will change before overwriting. Do not change the slug after the first import.

**Priority rationale**:
This breaks problems that are already live, so it is more serious than P3. It is below P1 because it only happens on a second migration and you can see it in the admin, while P1 can happen on the first run and nothing shows it.

---

### [P3] The page does not tell you what is done and what to do next

**Severity**: Medium

**Location**: `problems/templates/problems/index.html:207`, `:247-254`, `:314`; `problems/views.py:542`

**Description**:
There are four buttons and they must be clicked in the right order, but they are in different parts of the page. The names are also confusing. "Migrate Test Description to Database" actually saves the test inputs and outputs. The page does not show which steps are already done for a problem.

**Impact**:
- The test-case button is below the long test table, so it is easy to miss.
- The statement is shown with raw HTML tags, so it is hard to read and review.
- The solution is shown only after the problem is saved in the database.
- Every click loads everything from Polygon again, so each step is slow.
- Error messages are raw database errors. The message also says "all changes have been rolled back" even when files were already uploaded.

**Suggested Fix**:
Show the steps as a numbered list at the top, with a status for each one. Give the buttons clear names and keep them together. Show the statement the way students will see it. Show the solution right after fetch. Write simple error messages for the common cases.

**Priority rationale**:
It does not lose data by itself, and a person who knows the tool can manage. That is why it is third. But every user faces it on every migration, so it still belongs in the top three.

---

## Code Issues

### [C1] One very long view function does everything

**Severity**: High

**Location**: `problems/views.py:89-553` (`index()`)

**Description**:
The app has one URL and one view. All four buttons go to `index()`, and it checks hidden form fields to decide what to do. Calling Polygon, reading the HTML, saving to the database and uploading to storage are all inside this one function of about 460 lines.

**Impact**:
- A change for one button can break another button, because they share the same variables.
- I could not test one action alone. My tests have to run the whole page.
- The same code is written more than once. The solution is fetched in two places (`:156-184`, `:454-480`) and the "read from Redis or download" block is repeated (`:233`, `:411`, `:490`).
- Every click runs the full fetch again, even when I only want to upload.
- Validation uses `raise Exception` (`:321`, `:487`), so a missing difficulty and a real crash are handled the same way.

**Suggested Fix**:
Make one URL and one small view for each action. Move the real work into separate functions (fetch, save problem, save tests, upload) that return what they did. Use a Django form to validate difficulty and tags.

**Priority rationale**:
Most of the other fixes have to be done inside this function. While it stays like this, every change is risky and hard to test. So this should be done first.

---

### [C2] The `PolygonAPI` class does too many things and hides errors

**Severity**: High

**Location**: `problems/polygon_api.py:96`, `:311-312`, `:400-403`, `:696`, `:741`

**Description**:
The class is called `PolygonAPI`, but it does much more than call Polygon. It also unzips the package, reads and writes Redis, compiles the checker with `g++` and runs the upload. Errors are handled differently in every method. Some raise an error, and some just return an empty list or `None`.

**Impact**:
- When a method returns an empty list, the caller cannot know if the problem really has no tests or if Polygon was down. This is the reason behind P1.
- The Redis connection code is copied in four methods.
- `delete_problem_test_case_cache` looks for keys starting with `oj_dev_with_redis_storage_test_cases_`, but the app saves keys starting with `polygon_migration_test_cases_`. So it never deletes anything.
- The Polygon requests have no timeout, so one slow call can hang the page.
- Four methods are never used.

**Suggested Fix**:
Split the class into smaller parts: one only for Polygon calls, one for the Redis cache, one for the checker, and one for the upload. Make the Polygon part always raise an error when a call fails, and add a timeout. I already separated storage this way in `problems/storage.py`. Remove the unused methods.

**Priority rationale**:
This is why the tool reports success when something failed, and why it is hard to write tests. I put it after C1 because once the view is split, it is clear where each of these smaller parts will be used.

---

### [C3] Test cases have no fixed ID, and the same data is kept in two places

**Severity**: High

**Location**: `problems/models.py:58`, `:73`, `:104`, `:133-137`; `problems/views.py:501-534`

**Description**:
A test case in the database is known only by its position. The `order` field is not unique, and Polygon's own test number is not saved. Because of this, re-migration can only overwrite "the first N rows". Samples are stored twice, in the `SampleTestCase` table and as `is_sample` in `ProblemTestCase`. `test_case_count` is a separate number that is not connected to the real rows.

**Impact**:
- The numbers do not match between the database and storage. In my test, Polygon test 3 became `order = 2` in the database but file `03` in storage.
- After going from 20 tests to 12, `test_case_count` said 12 but the table had 20 rows.
- The `input` and `output` columns hold only 260 characters, and nothing in the row says it is cut.
- The slug must be unique but it is made from the title, which is not unique (see Q3).
- The model had `notes` and `genie_chat` fields with no migration. A fresh database failed until I added migration `0002`.

**Suggested Fix**:
Save Polygon's test number in `ProblemTestCase`, make it unique per problem, and use the same number for the file name in storage. Keep samples in one place only. Count the rows instead of storing `test_case_count`. Rename the cut columns to `input_preview` and `output_preview`. Save when the problem was migrated and from which Polygon revision.

**Priority rationale**:
This is the real cause of P2. It is third because it needs a database migration and a cleanup of existing rows, and that is safer to do after C1 and C2.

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
