"""
Tests for the migration page.

Polygon and cloud storage are replaced with fakes, so these run with only PostgreSQL:
    python manage.py test problems

The EdgeCaseTests are the evidence for the edge-case answers in ISSUES.md. Some of them
assert behaviour I think is wrong (stale rows, cut inputs). They are written to show what
the code does today, and should be changed together with the fix.
"""
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase, SimpleTestCase, override_settings

from .models import Problem, ProblemTestCase, SampleTestCase
from .polygon_api import PolygonAPI
from .storage import StorageBackend, StorageConfigError, get_storage


class FakeStorage(StorageBackend):
    """Keeps uploaded files in a dict instead of a bucket."""

    name = "fake"

    def __init__(self):
        self.files = {}

    def put_object(self, key, data):
        self.files[key] = data

    def delete_prefix(self, prefix):
        keys = [k for k in self.files if k.startswith(prefix)]
        for k in keys:
            del self.files[k]
        return len(keys)


class FakePolygon(PolygonAPI):
    """PolygonAPI with every network and Redis call replaced. Problems are set per test."""

    problems = {}

    def __init__(self):
        pass

    def _problem(self, problem_id):
        return self.problems[str(problem_id)]

    def _make_request(self, method_name, params=None, expect_json=True):
        if method_name == 'problem.checker':
            return 'std::wcmp.cpp'
        if method_name == 'problem.solutions':
            return []
        return None

    def get_problem_info(self, problem_id):
        return {'timeLimit': 1000, 'memoryLimit': 256}

    def download_and_extract_package(self, problem_id, package_type='standard'):
        title = self._problem(problem_id)['title']
        return (f'<html><body><div class="title">{title}</div>'
                '<div class="legend"><p>Statement</p></div></body></html>')

    def get_all_test_cases(self, problem_id, testset='tests'):
        return [dict(t) for t in self._problem(problem_id)['tests']]

    def get_test_cases(self, problem_id, testset='tests'):
        return self._problem(problem_id)['tests']

    def get_custom_checker_info(self, problem_id):
        return None

    # No Redis in tests: always behave like an empty cache.
    def get_test_cases_from_redis(self, polygon_id):
        return None

    def store_test_cases_in_redis(self, polygon_id, test_cases, expiry_hours=0.5):
        pass

    def clear_test_cases_from_redis(self, polygon_id):
        pass

    def delete_problem_test_case_cache(self, db_problem_id):
        pass


def make_tests(count, samples=0):
    return [
        {'index': i, 'input': f'{i}\n', 'output': f'{i * 2}\n', 'is_sample': i <= samples, 'description': ''}
        for i in range(1, count + 1)
    ]


class StorageTests(SimpleTestCase):

    def test_file_names(self):
        storage = FakeStorage()
        storage.upload_test_case(7, 1, "1 2\n", "3\n")
        storage.upload_test_case(7, 12, "5 5\n", "10\n")
        self.assertEqual(sorted(storage.files), [
            'test_cases/7/01', 'test_cases/7/01.a', 'test_cases/7/12', 'test_cases/7/12.a'])
        self.assertEqual(storage.files['test_cases/7/01'], b"1 2\n")
        self.assertEqual(storage.files['test_cases/7/01.a'], b"3\n")

    def test_empty_problem_only_touches_that_problem(self):
        storage = FakeStorage()
        storage.upload_test_case(7, 1, "a", "b")
        storage.upload_test_case(70, 1, "a", "b")
        self.assertEqual(storage.empty_problem(7), 2)
        self.assertEqual(sorted(storage.files), ['test_cases/70/01', 'test_cases/70/01.a'])

    @override_settings(STORAGE_PROVIDER='dropbox')
    def test_unknown_provider(self):
        with self.assertRaises(StorageConfigError):
            get_storage()

    @override_settings(STORAGE_PROVIDER='s3')
    def test_missing_s3_variables_are_named(self):
        with mock.patch.dict('os.environ', {}, clear=True):
            with self.assertRaises(StorageConfigError) as error:
                get_storage()
        self.assertIn('AWS_STORAGE_BUCKET_NAME', str(error.exception))


class EdgeCaseTests(TestCase):

    def setUp(self):
        user = get_user_model().objects.create_superuser(
            email='staff@example.com', password='x', username='staff', first_name='S', last_name='T',
            contact_number='0', college='c')
        self.client.force_login(user)
        self.storage = FakeStorage()
        FakePolygon.problems = {}
        for target, replacement in [('problems.views.PolygonAPI', FakePolygon),
                                    ('problems.views.get_storage', lambda: self.storage)]:
            patcher = mock.patch(target, replacement)
            patcher.start()
            self.addCleanup(patcher.stop)

    def post(self, polygon_id, **fields):
        return self.client.post('/', {'problem_id': polygon_id, **fields})

    def migrate_problem(self, polygon_id):
        return self.post(polygon_id, migrate_to_db='1', difficulty='easy', tags=['math', 'greedy'])

    def migrate_everything(self, polygon_id):
        self.migrate_problem(polygon_id)
        self.post(polygon_id, migrate_test_cases_to_db='1')
        return self.post(polygon_id, migrate_to_storage='1')

    def test_q1_no_samples(self):
        FakePolygon.problems['100'] = {'title': 'No Samples', 'tests': make_tests(15, samples=0)}
        response = self.migrate_problem('100')
        self.assertIn('created in database successfully', response.context['db_success'])
        self.assertNotIn('error', response.context)

        response = self.post('100', migrate_test_cases_to_db='1')
        self.assertIn('Successfully', response.context['success'])
        self.post('100', migrate_to_storage='1')

        problem = Problem.objects.get(polygon_id='100')
        self.assertEqual(SampleTestCase.objects.filter(problem=problem).count(), 0)
        self.assertEqual(ProblemTestCase.objects.filter(problem=problem).count(), 15)
        self.assertEqual(ProblemTestCase.objects.filter(problem=problem, is_sample=True).count(), 0)
        self.assertEqual(len(self.storage.files), 30)

    def test_q2_tests_removed_on_polygon(self):
        FakePolygon.problems['200'] = {'title': 'Shrinking', 'tests': make_tests(20, samples=3)}
        self.migrate_everything('200')
        problem = Problem.objects.get(polygon_id='200')
        self.assertEqual(ProblemTestCase.objects.filter(problem=problem).count(), 20)
        self.assertEqual(len(self.storage.files), 40)

        # The setter deletes tests 13-20 on Polygon, then we migrate again.
        FakePolygon.problems['200']['tests'] = make_tests(12, samples=3)
        response = self.migrate_everything('200')
        self.assertNotIn('error', response.context)

        problem.refresh_from_db()
        self.assertEqual(problem.test_case_count, 12)
        # Storage is replaced correctly...
        self.assertEqual(len(self.storage.files), 24)
        # ...but the 8 old rows are still in the database.
        self.assertEqual(ProblemTestCase.objects.filter(problem=problem).count(), 20)
        self.assertEqual(ProblemTestCase.objects.get(problem=problem, order=20).input, '20')

    def test_q2_samples_removed_on_polygon(self):
        FakePolygon.problems['201'] = {'title': 'Fewer Samples', 'tests': make_tests(5, samples=3)}
        self.migrate_problem('201')
        FakePolygon.problems['201']['tests'] = make_tests(5, samples=1)
        self.migrate_problem('201')
        problem = Problem.objects.get(polygon_id='201')
        self.assertEqual(SampleTestCase.objects.filter(problem=problem).count(), 3)

    def test_q3_same_title(self):
        FakePolygon.problems['300'] = {'title': 'Two Sum', 'tests': make_tests(3, samples=1)}
        FakePolygon.problems['301'] = {'title': 'Two Sum', 'tests': make_tests(3, samples=1)}
        self.migrate_problem('300')
        response = self.migrate_problem('301')

        self.assertIn('rolled back', response.context['error'])
        self.assertIn('problems_problem_slug_key', response.context['error'])
        self.assertFalse(Problem.objects.filter(polygon_id='301').exists())
        self.assertEqual(Problem.objects.filter(slug='two-sum').count(), 1)

    def test_q4_what_the_test_case_step_drops(self):
        long_input = ' '.join(str(n) for n in range(1000)) + '\n'
        FakePolygon.problems['400'] = {'title': 'Lossy', 'tests': [
            {'index': 1, 'input': long_input, 'output': 'ok\n\n', 'is_sample': False, 'description': ''},
            {'index': 2, 'input': '5\n', 'output': '', 'is_sample': False, 'description': 'empty answer'},
            {'index': 3, 'input': '7\n', 'output': '7\n', 'is_sample': False, 'description': ''},
        ]}
        self.migrate_problem('400')
        response = self.post('400', migrate_test_cases_to_db='1')
        self.assertIn('Successfully', response.context['success'])
        self.post('400', migrate_to_storage='1')

        rows = list(ProblemTestCase.objects.filter(problem__polygon_id='400').order_by('order'))
        # Test 2 (empty answer) was skipped without any message.
        self.assertEqual(len(rows), 2)
        # Input cut at 260 characters, trailing newlines removed.
        self.assertEqual(len(long_input), 3890)
        self.assertEqual(len(rows[0].input), 260)
        self.assertEqual(rows[0].output, 'ok')
        # Polygon test 3 is "order 2" in the database but file 03 in storage.
        self.assertEqual(rows[1].input, '7')
        self.assertEqual(rows[1].order, 2)
        folder = f"test_cases/{rows[0].problem_id}/"
        self.assertEqual(sorted(self.storage.files), [
            folder + '01', folder + '01.a', folder + '03', folder + '03.a'])
        # Storage has the full file.
        self.assertEqual(len(self.storage.files[folder + '01']), 3890)
