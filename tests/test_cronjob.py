"""Render the cronjob chart with Helm; run with unittest and PyYAML installed."""
from pathlib import Path
import subprocess
import tempfile
import unittest

import yaml

CHART = Path(__file__).resolve().parents[1] / 'charts/cronjob'


def render(values, namespace='jobs'):
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / 'values.yaml'
        path.write_text(yaml.safe_dump(values))
        result = subprocess.run(['helm', 'template', 'nightly', str(CHART), '--namespace', namespace, '-f', str(path)],
                                check=True, capture_output=True, text=True)
    return {doc['kind']: doc for doc in yaml.safe_load_all(result.stdout) if doc}


class CronJobTests(unittest.TestCase):
    def test_rbac_needs_its_own_service_account(self):
        rules = [{'apiGroups': [''], 'resources': ['pods'], 'verbs': ['list']}]
        # Without a ServiceAccount the rules would go to the namespace's default ServiceAccount.
        with self.assertRaises(subprocess.CalledProcessError) as error:
            render({'rbac': {'create': True, 'rules': rules}})
        self.assertIn('rbac.create requires a ServiceAccount', error.exception.stderr)
        docs = render({'rbac': {'create': True, 'rules': rules}, 'serviceAccount': {'create': True}})
        binding = docs['ClusterRoleBinding']
        self.assertEqual(binding['subjects'], [{'kind': 'ServiceAccount', 'name': 'nightly-cronjob', 'namespace': 'jobs'}])
        self.assertEqual(docs['ClusterRole']['metadata']['name'], 'jobs-nightly-cronjob')
        self.assertEqual(binding['roleRef']['name'], 'jobs-nightly-cronjob')
        self.assertEqual(docs['CronJob']['spec']['jobTemplate']['spec']['template']['spec']['serviceAccountName'], 'nightly-cronjob')
        # The same release in another namespace gets its own cluster-scoped names.
        other = render({'rbac': {'create': True}, 'serviceAccount': {'create': True}}, namespace='batch')
        self.assertEqual(other['ClusterRoleBinding']['metadata']['name'], 'batch-nightly-cronjob')
        existing = render({'rbac': {'create': True}, 'serviceAccount': {'name': 'runner'}})['ClusterRoleBinding']
        self.assertEqual(existing['subjects'][0]['name'], 'runner')

    def test_zero_values_are_rendered_as_given(self):
        values = {'successfulJobsHistoryLimit': 0, 'failedJobsHistoryLimit': 0, 'backoffLimit': 0, 'ttlSecondsAfterFinished': 0}
        spec = render(values)['CronJob']['spec']
        self.assertEqual((spec['successfulJobsHistoryLimit'], spec['failedJobsHistoryLimit']), (0, 0))
        self.assertEqual(spec['jobTemplate']['spec']['backoffLimit'], 0)
        self.assertEqual(spec['jobTemplate']['spec']['ttlSecondsAfterFinished'], 0)
        self.assertNotIn('ttlSecondsAfterFinished', render({})['CronJob']['spec']['jobTemplate']['spec'])
        workflow = render({'type': 'CronWorkflow', **values,
                           'cronWorkflow': {'ttlSecondsAfterSuccess': 0, 'ttlSecondsAfterFailure': 0}})['CronWorkflow']['spec']
        self.assertEqual((workflow['successfulJobsHistoryLimit'], workflow['failedJobsHistoryLimit']), (0, 0))
        self.assertEqual(workflow['workflowSpec']['ttlStrategy'], {'secondsAfterSuccess': 0, 'secondsAfterFailure': 0})

    def test_env_sources_reference_only_rendered_objects(self):
        for kind, container in (('CronJob', lambda d: d['spec']['jobTemplate']['spec']['template']['spec']['containers'][0]),
                                ('CronWorkflow', lambda d: next(t for t in d['spec']['workflowSpec']['templates'] if t['name'] == 'main')['container'])):
            with self.subTest(kind):
                docs = render({'type': kind, 'configmap': {'enabled': True}, 'secret': {'enabled': True}})
                self.assertNotIn('ConfigMap', docs)
                self.assertNotIn('envFrom', container(docs[kind]))
                docs = render({'type': kind, 'configmap': {'enabled': True, 'data': {'A': '1'}}, 'secret': {'enabled': True}})
                self.assertEqual(container(docs[kind])['envFrom'], [{'configMapRef': {'name': 'nightly-cronjob'}}])


if __name__ == '__main__':
    unittest.main()
