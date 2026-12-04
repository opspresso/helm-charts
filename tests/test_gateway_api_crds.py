"""Render the gateway-api-crds chart with Helm; run with unittest and PyYAML installed."""
from pathlib import Path
import subprocess
import unittest

import yaml

CHART = Path(__file__).resolve().parents[1] / 'charts/gateway-api-crds'


class GatewayApiCrdsTests(unittest.TestCase):
    def test_uninstall_keeps_every_crd_and_installs_the_upstream_objects_unchanged(self):
        result = subprocess.run(['helm', 'template', 'crds', str(CHART)], check=True, capture_output=True, text=True)
        rendered = [doc for doc in yaml.safe_load_all(result.stdout) if doc]
        upstream = [doc for doc in yaml.safe_load_all((CHART / 'files/standard-install.yaml').read_text()) if doc]
        self.assertEqual([(d['kind'], d['metadata']['name']) for d in rendered],
                         [(d['kind'], d['metadata']['name']) for d in upstream])
        self.assertEqual(sum(d['kind'] == 'CustomResourceDefinition' for d in rendered), 10)
        for doc, source in zip(rendered, upstream):
            with self.subTest(doc['metadata']['name']):
                policy = doc['metadata']['annotations'].pop('helm.sh/resource-policy', None)
                # Deleting a CRD deletes every object of its kind in the cluster.
                self.assertEqual(policy, 'keep' if doc['kind'] == 'CustomResourceDefinition' else None)
                self.assertEqual(doc, source)


if __name__ == '__main__':
    unittest.main()
