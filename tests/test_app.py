"""Render public app options with Helm; run with unittest and PyYAML installed."""
from pathlib import Path
import subprocess
import tempfile
import unittest

import yaml


CHART = Path(__file__).resolve().parents[1] / 'charts/app'
# The default container security context of every workload and Job.
HARDENED = {'allowPrivilegeEscalation': False, 'capabilities': {'drop': ['ALL']}, 'runAsNonRoot': True,
            'seccompProfile': {'type': 'RuntimeDefault'}}


def render(values):
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / 'values.yaml'
        path.write_text(yaml.safe_dump(values))
        result = subprocess.run(['helm', 'template', 'test', str(CHART),
                                 '--api-versions', 'monitoring.coreos.com/v1',
                                 '-f', str(path)], check=True, capture_output=True, text=True)
    return [doc for doc in yaml.safe_load_all(result.stdout) if doc]


def crd_schema(kind):
    """The openAPIV3Schema of a Gateway API CRD that the gateway-api-crds chart installs."""
    path = CHART.parent / 'gateway-api-crds/files/standard-install.yaml'
    for doc in yaml.safe_load_all(path.read_text()):
        if doc and doc['kind'] == 'CustomResourceDefinition' and doc['spec']['names']['kind'] == kind:
            return next(v for v in doc['spec']['versions'] if v['storage'])['schema']['openAPIV3Schema']
    raise AssertionError(kind)


def schema_errors(value, schema, path='spec'):
    """Required fields, types and unknown fields; the API server rejects or drops what this reports."""
    errors = []
    kind = schema.get('type')
    if kind == 'object':
        if not isinstance(value, dict):
            return [f'{path}: not an object']
        errors += [f'{path}.{key}: required' for key in schema.get('required', []) if key not in value]
        properties = schema.get('properties')
        for key, item in value.items():
            if properties is not None and key not in properties:
                errors.append(f'{path}.{key}: unknown field')
            elif properties is not None:
                errors += schema_errors(item, properties[key], f'{path}.{key}')
    elif kind == 'array':
        if not isinstance(value, list):
            return [f'{path}: not an array']
        for index, item in enumerate(value):
            errors += schema_errors(item, schema['items'], f'{path}[{index}]')
    elif kind == 'string' and not isinstance(value, str):
        errors.append(f'{path}: not a string')
    return errors


def selects(selector, labels):
    """Whether a label selector with matchLabels and In/NotIn matchExpressions selects the labels."""
    if any(labels.get(key) != value for key, value in selector.get('matchLabels', {}).items()):
        return False
    for expression in selector.get('matchExpressions', []):
        present = labels.get(expression['key']) in expression['values']
        if present != (expression['operator'] == 'In'):
            return False
    return True


class AppTests(unittest.TestCase):
    def test_connection_probe_reserves_resources_only_on_reserved_platforms(self):
        resources = {'requests': {'cpu': '100m', 'memory': '128Mi'}, 'limits': {'memory': '256Mi'}}
        pod = next(d for d in render({'resources': resources}) if d['kind'] == 'Pod')
        self.assertEqual(pod['spec']['containers'][0]['resources'], {'requests': {'cpu': '10m', 'memory': '16Mi'}, 'limits': {'memory': '64Mi'}})
        pod = next(d for d in render({'resources': None}) if d['kind'] == 'Pod')
        self.assertNotIn('resources', pod['spec']['containers'][0])

    def test_additional_config_and_pod_annotations_follow_their_inputs(self):
        values = {'capacity': 8, 'raw': {'enabled': True, 'parentTemplates': [
            'apiVersion: v1\nkind: ConfigMap\nmetadata: {name: additional}\ndata: {CAPACITY: {{ .Values.capacity | quote }}}',
        ]}, 'podAnnotations': {'checksum/capacity': '{{ .Values.capacity | toString | sha256sum }}'}}
        before = render(values)
        values['capacity'] = 32
        after = render(values)
        config = next(d for d in after if d['kind'] == 'ConfigMap')
        self.assertEqual(config['data'], {'CAPACITY': '32'})
        old = next(d for d in before if d['kind'] == 'Deployment')['spec']['template']['metadata']['annotations']
        new = next(d for d in after if d['kind'] == 'Deployment')['spec']['template']['metadata']['annotations']
        self.assertNotEqual(old['checksum/capacity'], new['checksum/capacity'])

    def test_defaults_preserve_web_app(self):
        docs = render({})
        self.assertEqual({doc['kind'] for doc in docs}, {'Deployment', 'Service', 'Pod'})
        pod = next(d for d in docs if d['kind'] == 'Deployment')['spec']['template']['spec']
        self.assertNotIn('automountServiceAccountToken', pod)
        self.assertEqual(pod['containers'][0]['name'], 'app')
        self.assertEqual(pod['containers'][0]['image'], 'nginx:latest')

    def test_worker_disables_service_and_connection_test(self):
        refs = [{'secretRef': {'name': 'shared'}}, {'configMapRef': {'name': 'overrides'}}]
        image = 'registry.example:5000/worker@sha256:' + 'a' * 64
        docs = render({'service': {'enabled': False}, 'containerName': 'worker',
                       'automountServiceAccountToken': False, 'envFrom': refs,
                       'image': {'reference': image},
                       'controller': {'annotations': {'argocd.argoproj.io/sync-wave': '1'}}})
        self.assertEqual(len(docs), 1)
        deployment = docs[0]
        self.assertEqual(deployment['metadata']['annotations']['argocd.argoproj.io/sync-wave'], '1')
        pod = deployment['spec']['template']['spec']
        self.assertIs(pod['automountServiceAccountToken'], False)
        container = pod['containers'][0]
        self.assertEqual(container['name'], 'worker')
        self.assertEqual(container['image'], image)
        self.assertEqual(container['envFrom'], refs)
        self.assertNotIn('ports', container)

    def test_explicit_extra_ports_survive_without_service(self):
        ports = [{'name': 'metrics', 'containerPort': 9090}]
        docs = render({'service': {'enabled': False}, 'extraPorts': ports,
                       'automountServiceAccountToken': True})
        pod = docs[0]['spec']['template']['spec']
        self.assertEqual(pod['containers'][0]['ports'], ports)
        self.assertIs(pod['automountServiceAccountToken'], True)

    def test_controller_can_be_rendered_by_parent(self):
        self.assertEqual(render({'controller': {'enabled': False}, 'service': {'enabled': False}}), [])

    def test_extra_worker_tracks_image_without_inheriting_web_configuration(self):
        docs = render({'image': {'repository': 'example/app', 'tag': 'v9'},
                       'replicaCount': 4, 'configmap': {'enabled': True, 'data': {'WEB_ONLY': 'yes'}},
                       'readinessProbe': {'httpGet': {'path': '/ready', 'port': 3000}},
                       'workloads': {'worker': {'fullnameOverride': 'worker',
                                                'containerName': 'worker', 'service': {'enabled': False},
                                                'command': ['node', 'worker.js'],
                                                'overrides': 'image: {{ toYaml .Values.image | nindent 2 }}'}}})
        worker = next(d for d in docs if d['kind'] == 'Deployment' and d['metadata']['name'] == 'worker')
        self.assertEqual(worker['spec']['replicas'], 1)
        container = worker['spec']['template']['spec']['containers'][0]
        self.assertEqual(container['image'], 'example/app:v9')
        self.assertEqual(container['command'], ['node', 'worker.js'])
        self.assertNotIn('envFrom', container)
        self.assertNotIn('readinessProbe', container)
        self.assertNotIn('ports', container)

    def test_worker_renders_its_own_objects_under_a_derived_name(self):
        metrics = [{'type': 'Resource', 'resource': {'name': 'cpu', 'target': {'type': 'Utilization', 'averageUtilization': 60}}}]
        docs = render({'workloads': {'queueWorker': {
            'service': {'enabled': False}, 'pdb': {'enabled': True},
            'configmap': {'enabled': True, 'data': {'QUEUE': 'jobs'}},
            'autoscaling': {'enabled': True, 'minReplicas': 2, 'maxReplicas': 4, 'metrics': metrics}}}})
        name = 'test-app-queue-worker'
        objects = {(d['kind'], d['metadata']['name']) for d in docs}
        for kind in ('Deployment', 'ConfigMap', 'HorizontalPodAutoscaler', 'PodDisruptionBudget'):
            self.assertIn((kind, name), objects)
        self.assertNotIn(('Service', name), objects)
        worker = next(d for d in docs if d['kind'] == 'Deployment' and d['metadata']['name'] == name)
        self.assertNotIn('replicas', worker['spec'])
        self.assertEqual(worker['spec']['template']['spec']['containers'][0]['envFrom'], [{'configMapRef': {'name': name}}])
        pdb = next(d for d in docs if d['kind'] == 'PodDisruptionBudget')
        self.assertEqual(pdb['spec']['selector']['matchLabels']['app.kubernetes.io/name'], name)

    def test_workload_names_must_be_unique(self):
        with self.assertRaises(subprocess.CalledProcessError):
            render({'workloads': {'worker': {'fullnameOverride': 'test-app'}}})
        with self.assertRaises(subprocess.CalledProcessError):
            render({'workloads': {'a': {'fullnameOverride': 'same'}, 'b': {'fullnameOverride': 'same'}}})
        shared = {'enabled': True, 'name': 'credentials', 'data': [{'key': '/k', 'name': 'K'}]}
        with self.assertRaises(subprocess.CalledProcessError):
            render({'service': {'enabled': False}, 'externalSecrets': shared,
                    'workloads': {'worker': {'service': {'enabled': False}, 'externalSecrets': shared}}})
        names = {d['metadata']['name'] for d in render({'fullnameOverride': 'x' * 63, 'service': {'enabled': False},
                                                        'workloads': {'a': {}, 'b': {}}})}
        self.assertEqual(len(names), 3)
        self.assertTrue(all(len(n) <= 63 for n in names))
        self.assertIn('x' * 61 + '-a', names)

    def test_main_app_can_be_omitted_while_workers_render(self):
        docs = render({'enabled': False, 'workloads': {'worker': {'service': {'enabled': False}}}})
        self.assertEqual([(d['kind'], d['metadata']['name']) for d in docs], [('Deployment', 'test-app-worker')])

    def test_service_exposes_extra_ports(self):
        extra = [{'name': 'metrics', 'port': 9090, 'targetPort': 'metrics', 'protocol': 'TCP'}]
        docs = render({'service': {'extraPorts': extra},
                       'extraPorts': [{'name': 'metrics', 'containerPort': 9090}]})
        service = next(d for d in docs if d['kind'] == 'Service')
        self.assertEqual([p['name'] for p in service['spec']['ports']], ['http', 'metrics'])
        self.assertEqual(service['spec']['ports'][1], extra[0])

    def test_routes_follow_path_and_reject_unknown_types(self):
        docs = render({'routing': {'istio': {'enabled': True}, 'path': '/api', 'pathType': 'Exact'}})
        service = next(d for d in docs if d['kind'] == 'VirtualService')
        self.assertEqual(service['spec']['http'][0]['match'], [{'uri': {'exact': '/api'}}])
        docs = render({'routing': {'istio': {'enabled': True}, 'path': '/api/'}})
        match = next(d for d in docs if d['kind'] == 'VirtualService')['spec']['http'][0]['match']
        self.assertEqual(match, [{'uri': {'exact': '/api'}}, {'uri': {'prefix': '/api/'}}])
        docs = render({'routing': {'istio': {'enabled': True}}})
        match = next(d for d in docs if d['kind'] == 'VirtualService')['spec']['http'][0]['match']
        self.assertEqual(match, [{'uri': {'prefix': '/'}}])
        with self.assertRaises(subprocess.CalledProcessError):
            render({'routing': {'httpRoute': {'enabled': True}, 'pathType': 'ImplementationSpecific'}})

    def test_http_route_rules_default_to_the_app_path_and_service(self):
        def rules(httpRoute, **routing):
            docs = render({'service': {'port': 8081},
                           'routing': {'path': '/api', **routing, 'httpRoute': {'enabled': True, **httpRoute}}})
            return next(d for d in docs if d['kind'] == 'HTTPRoute')['spec']['rules']
        app = [{'name': 'test-app', 'port': 8081}]
        self.assertEqual(rules({}), [{'matches': [{'path': {'type': 'PathPrefix', 'value': '/api'}}], 'backendRefs': app}])
        client = {'matches': [{'path': {'type': 'PathPrefix', 'value': '/v2'}}, {'path': {'type': 'PathPrefix', 'value': '/repository/'}}],
                  'filters': [{'type': 'RequestHeaderModifier', 'requestHeaderModifier': {'remove': ['X-Auth-Request-User']}}],
                  'timeouts': {'request': '300s'}}
        other = {'name': 'other', 'port': 9000}
        self.assertEqual(rules({'rules': [client, {}, {'matches': [], 'backendRefs': [other]}]}, pathType='Exact'), [
            {**client, 'backendRefs': app},
            {'matches': [{'path': {'type': 'Exact', 'value': '/api'}}], 'backendRefs': app},
            {'matches': [], 'backendRefs': [other]}])
        for invalid in (['/api'], {'api': {}}):
            with self.assertRaises(subprocess.CalledProcessError):
                rules({'rules': invalid})

    def test_connection_test_runs_unprivileged(self):
        pod = next(d for d in render({}) if d['kind'] == 'Pod')
        self.assertIs(pod['spec']['securityContext']['runAsNonRoot'], True)
        container = pod['spec']['containers'][0]
        self.assertEqual(container['image'], 'busybox:1.37')
        self.assertEqual(container['args'][-1], 'http://test-app:80')
        self.assertIs(container['securityContext']['readOnlyRootFilesystem'], True)

    def test_raw_uses_main_context_and_omits_disabled_documents(self):
        docs = render({'image': {'tag': 'v9'}, 'raw': {'enabled': True, 'parentTemplates': [
            'apiVersion: v1\nkind: ConfigMap\nmetadata: {name: extra}\ndata: {version: {{ .Values.image.tag | quote }}}',
            '{{ if false }}apiVersion: v1\nkind: ConfigMap{{ end }}',
        ]}})
        extra = next(d for d in docs if d['kind'] == 'ConfigMap')
        self.assertEqual(extra['data']['version'], 'v9')
        self.assertTrue(all('kind' in d and 'apiVersion' in d for d in docs))
        with self.assertRaises(subprocess.CalledProcessError):
            render({'raw': {'enabled': True, 'parentTemplates': ['broken: [']}})

    def test_containers_run_without_root_escalation_or_capabilities_by_default(self):
        docs = render({'workloads': {'worker': {'service': {'enabled': False}, 'command': ['worker']}}})
        deployments = [d for d in docs if d['kind'] == 'Deployment']
        self.assertEqual(len(deployments), 2)
        for deployment in deployments:
            with self.subTest(deployment['metadata']['name']):
                pod = deployment['spec']['template']['spec']
                self.assertEqual(pod['containers'][0]['securityContext'], HARDENED)
                # Pod level stays empty: an injected root container, such as istio-init, must still start.
                self.assertNotIn('securityContext', pod)
        # Keys merge with the defaults; an image that must run as root sets runAsNonRoot false. null is not the
        # documented way: a wrapper chart's own values.yaml cannot remove a subchart default with it.
        def container(values):
            return next(d for d in render(values) if d['kind'] == 'Deployment')['spec']['template']['spec']['containers'][0]
        self.assertEqual(container({'securityContext': {'runAsUser': 1000, 'runAsGroup': 1000}})['securityContext'],
                         {**HARDENED, 'runAsUser': 1000, 'runAsGroup': 1000})
        context = container({'securityContext': {'runAsNonRoot': False}})['securityContext']
        self.assertIs(context['runAsNonRoot'], False)
        self.assertFalse(context['allowPrivilegeEscalation'])

    def test_backend_tls_policy_targets_the_app_service_and_passes_the_v1_schema(self):
        validation = {'hostname': 'app.example.com', 'caCertificateRefs': [{'group': '', 'kind': 'ConfigMap', 'name': 'app-ca'}]}
        routing = {'httpRoute': {'enabled': True}, 'backendTLSPolicy': {'enabled': True, 'validation': validation}}
        policy = next(d for d in render({'routing': routing}) if d['kind'] == 'BackendTLSPolicy')
        self.assertEqual(policy['spec']['targetRefs'], [{'group': '', 'kind': 'Service', 'name': 'test-app'}])
        self.assertEqual(policy['spec']['validation'], validation)
        self.assertEqual(schema_errors(policy['spec'], crd_schema('BackendTLSPolicy')['properties']['spec']), [])
        known = {'hostname': 'app.example.com', 'wellKnownCACertificates': 'System'}
        policy = next(d for d in render({'routing': {**routing, 'backendTLSPolicy': {'enabled': True, 'validation': known}}})
                      if d['kind'] == 'BackendTLSPolicy')
        self.assertEqual(policy['spec']['validation'], known)
        # The schema requires a hostname and exactly one source of trusted certificates.
        for invalid in ({}, {'hostname': 'app.example.com'}, {**validation, 'wellKnownCACertificates': 'System'}):
            with self.subTest(validation=invalid), self.assertRaises(subprocess.CalledProcessError):
                render({'routing': {**routing, 'backendTLSPolicy': {'enabled': True, 'validation': invalid}}})

    def test_generated_env_sources_reference_only_rendered_objects(self):
        docs = render({'configmap': {'enabled': True}, 'secret': {'enabled': True}})
        self.assertEqual({d['kind'] for d in docs}, {'Deployment', 'Service', 'Pod'})
        self.assertNotIn('envFrom', next(d for d in docs if d['kind'] == 'Deployment')['spec']['template']['spec']['containers'][0])
        docs = render({'configmap': {'enabled': True, 'data': {'A': '1'}}, 'secret': {'enabled': True},
                       'additionalSecret': {'enabled': True, 'names': ['shared']}})
        container = next(d for d in docs if d['kind'] == 'Deployment')['spec']['template']['spec']['containers'][0]
        self.assertEqual(container['envFrom'], [{'configMapRef': {'name': 'test-app'}}, {'secretRef': {'name': 'shared'}}])

    def test_istio_gateway_listens_on_the_gateway_port_and_routes_to_the_service_port(self):
        docs = render({'routing': {'istio': {'enabled': True}}, 'service': {'port': 8080}})
        gateway = next(d for d in docs if d['kind'] == 'Gateway')
        self.assertEqual(gateway['spec']['servers'][0]['port']['number'], 80)
        route = next(d for d in docs if d['kind'] == 'VirtualService')
        self.assertEqual(route['spec']['http'][0]['route'][0]['destination']['port']['number'], 8080)
        docs = render({'routing': {'istio': {'enabled': True, 'gateway': {'port': 8443}}}})
        self.assertEqual(next(d for d in docs if d['kind'] == 'Gateway')['spec']['servers'][0]['port']['number'], 8443)

    def test_monitor_keeps_authentication_and_optional_endpoint_fields(self):
        endpoints = [{'port': 'http', 'path': '/metrics', 'interval': '15s',
                      'authorization': {'type': 'Bearer', 'credentials': {'name': 'metrics', 'key': 'token'}},
                      'tlsConfig': {'serverName': 'metrics.example'}, 'scrapeTimeout': '5s',
                      'relabelings': [{'action': 'keep', 'sourceLabels': ['__name__'], 'regex': 'app_.*'}]}]
        docs = render({'serviceMonitor': {'enabled': True, 'endpoints': endpoints}})
        monitor = next(d for d in docs if d['kind'] == 'ServiceMonitor')
        self.assertEqual(monitor['spec']['endpoints'], endpoints)
        service = next(d for d in docs if d['kind'] == 'Service')
        self.assertTrue(selects(monitor['spec']['selector'], service['metadata']['labels']))

    def test_external_secrets_read_a_release_store_and_find_paths(self):
        values = {'path': '/apps/demo', 'externalSecrets': {
            'enabled': True, 'name': 'app-env', 'optional': True, 'refreshInterval': '5m',
            'secretStore': {'enabled': True, 'name': 'tenant', 'provider': {
                'aws': {'service': 'SecretsManager', 'region': '{{ .Values.region }}'}}},
            'dataFrom': [{'find': {'path': '{{ .Values.path }}', 'name': {'regexp': '.*'}}}]}, 'region': 'us-east-1'}
        docs = render(values)
        store = next(d for d in docs if d['kind'] == 'SecretStore')
        self.assertEqual(store['metadata']['name'], 'tenant')
        self.assertEqual(store['spec']['provider']['aws']['region'], 'us-east-1')
        secret = next(d for d in docs if d['kind'] == 'ExternalSecret')
        self.assertEqual(secret['metadata']['name'], 'app-env')
        self.assertEqual(secret['spec']['secretStoreRef'], {'kind': 'SecretStore', 'name': 'tenant'})
        self.assertEqual(secret['spec']['target'], {'name': 'app-env'})
        self.assertEqual(secret['spec']['dataFrom'][0]['find']['path'], '/apps/demo')
        self.assertNotIn('data', secret['spec'])
        container = next(d for d in docs if d['kind'] == 'Deployment')['spec']['template']['spec']['containers'][0]
        self.assertEqual(container['envFrom'], [{'secretRef': {'name': 'app-env', 'optional': True}}])
        with self.assertRaises(subprocess.CalledProcessError):
            render({'externalSecrets': {'enabled': True, 'secretStore': {'enabled': True}}})
        docs = render({'externalSecrets': {'enabled': True, 'name': '123', 'data': [{'key': 'k', 'name': 'K'}]}})
        self.assertEqual(next(d for d in docs if d['kind'] == 'ExternalSecret')['metadata']['name'], '123')

    def test_external_secret_annotations_keep_the_sync_wave(self):
        docs = render({'externalSecrets': {'enabled': True, 'annotations': {'force-sync': 'delivery-1'},
                                           'data': [{'key': '/k8s/demo', 'name': 'TOKEN'}]}})
        secret = next(d for d in docs if d['kind'] == 'ExternalSecret')
        self.assertEqual(secret['metadata']['annotations'], {'argocd.argoproj.io/sync-wave': '-1', 'force-sync': 'delivery-1'})

    def test_external_secret_deletion_policy_is_set_only_when_given(self):
        values = {'enabled': True, 'data': [{'key': '/k8s/demo', 'name': 'TOKEN'}]}
        secret = next(d for d in render({'externalSecrets': values}) if d['kind'] == 'ExternalSecret')
        self.assertNotIn('deletionPolicy', secret['spec']['target'])
        docs = render({'externalSecrets': {**values, 'deletionPolicy': 'Delete'}})
        secret = next(d for d in docs if d['kind'] == 'ExternalSecret')
        self.assertEqual(secret['spec']['target']['deletionPolicy'], 'Delete')

    def test_external_secrets_keep_the_cluster_store_and_default_name(self):
        docs = render({'externalSecrets': {'enabled': True, 'data': [{'key': '/k8s/demo', 'name': 'TOKEN'}]}})
        self.assertNotIn('SecretStore', {d['kind'] for d in docs})
        secret = next(d for d in docs if d['kind'] == 'ExternalSecret')
        self.assertEqual(secret['metadata']['name'], 'test-app-external')
        self.assertEqual(secret['spec']['secretStoreRef'], {'kind': 'ClusterSecretStore', 'name': 'secrets-manager'})
        self.assertEqual(secret['spec']['data'], [{'remoteRef': {'key': '/k8s/demo'}, 'secretKey': 'TOKEN'}])
        container = next(d for d in docs if d['kind'] == 'Deployment')['spec']['template']['spec']['containers'][0]
        self.assertEqual(container['envFrom'], [{'secretRef': {'name': 'test-app-external'}}])

    def test_network_policy_selects_the_release_and_checks_directions(self):
        ingress = [{'from': [{'podSelector': {}}]}]
        egress = [{'to': [{'ipBlock': {'cidr': '0.0.0.0/0'}}], 'ports': [{'protocol': 'TCP', 'port': 443}]}]
        docs = render({'networkPolicy': {'enabled': True, 'policyTypes': ['Ingress', 'Egress'],
                                         'ingress': ingress, 'egress': egress},
                       'workloads': {'worker': {'service': {'enabled': False}}}})
        policy = next(d for d in docs if d['kind'] == 'NetworkPolicy')
        self.assertEqual(policy['spec']['podSelector'], {'matchLabels': {'app.kubernetes.io/instance': 'test'}})
        self.assertEqual(policy['spec']['ingress'], ingress)
        self.assertEqual(policy['spec']['egress'], egress)
        for deployment in (d for d in docs if d['kind'] == 'Deployment'):
            self.assertEqual(deployment['spec']['template']['metadata']['labels']['app.kubernetes.io/instance'], 'test')
        deny = next(d for d in render({'networkPolicy': {'enabled': True, 'policyTypes': ['Egress']}}) if d['kind'] == 'NetworkPolicy')
        self.assertEqual(deny['spec']['policyTypes'], ['Egress'])
        self.assertNotIn('egress', deny['spec'])
        with self.assertRaises(subprocess.CalledProcessError):
            render({'networkPolicy': {'enabled': True},
                    'workloads': {'worker': {'service': {'enabled': False}, 'namespaceOverride': 'other'}}})
        for policy in ({'egress': egress}, {'policyTypes': ['Ingress', 'Other']}, {'policyTypes': []}):
            with self.assertRaises(subprocess.CalledProcessError):
                render({'networkPolicy': {'enabled': True, **policy}})

    def test_network_policy_app_port_rule_comes_first(self):
        peers = [{'namespaceSelector': {'matchLabels': {'kubernetes.io/metadata.name': 'istio-system'}}}]
        extra = [{'from': [{'namespaceSelector': {'matchLabels': {'kubernetes.io/metadata.name': 'monitoring'}}}],
                  'ports': [{'protocol': 'TCP', 'port': 15090}]}]
        values = {'service': {'targetPort': 3400}, 'networkPolicy': {
            'enabled': True, 'appPort': {'sameNamespace': True, 'from': peers, 'namespaces': ['studio']}, 'ingress': extra}}
        policy = next(d for d in render(values) if d['kind'] == 'NetworkPolicy')
        studio = {'namespaceSelector': {'matchLabels': {'kubernetes.io/metadata.name': 'studio'}}}
        self.assertEqual(policy['spec']['ingress'], [
            {'from': [{'podSelector': {}}, *peers, studio], 'ports': [{'protocol': 'TCP', 'port': 3400}]}, *extra])
        # The rule follows the Service protocol, like the container port.
        udp = next(d for d in render({'service': {'targetPort': 3400, 'protocol': 'UDP'}, 'networkPolicy': {
            'enabled': True, 'appPort': {'sameNamespace': True}}}) if d['kind'] == 'NetworkPolicy')
        self.assertEqual(udp['spec']['ingress'], [{'from': [{'podSelector': {}}], 'ports': [{'protocol': 'UDP', 'port': 3400}]}])
        # Unset, appPort adds no rule, so an existing policy keeps exactly its rules.
        policy = next(d for d in render({'networkPolicy': {'enabled': True, 'ingress': extra}}) if d['kind'] == 'NetworkPolicy')
        self.assertEqual(policy['spec']['ingress'], extra)
        with self.assertRaises(subprocess.CalledProcessError):
            render({'networkPolicy': {'enabled': True, 'policyTypes': ['Egress'], 'appPort': {'sameNamespace': True}}})

    def test_ecr_pull_secret_writes_the_generator_token_as_a_docker_config(self):
        self.assertFalse([d for d in render({}) if d['kind'] in {'ECRAuthorizationToken', 'ExternalSecret'}])
        docs = render({'ecrPullSecret': {'enabled': True, 'region': 'ap-northeast-2'}})
        generator = next(d for d in docs if d['kind'] == 'ECRAuthorizationToken')
        secret = next(d for d in docs if d['kind'] == 'ExternalSecret')
        self.assertEqual(generator['metadata']['name'], 'test-app-ecr')
        self.assertEqual(generator['spec'], {'region': 'ap-northeast-2'})
        self.assertEqual(secret['metadata']['name'], 'ecr-registry')
        self.assertEqual(secret['spec']['target']['name'], 'ecr-registry')
        self.assertEqual(secret['spec']['target']['template']['type'], 'kubernetes.io/dockerconfigjson')
        # External Secrets, not Helm, fills the fields from the generator output.
        config = secret['spec']['target']['template']['data']['.dockerconfigjson']
        self.assertIn('"{{ .proxy_endpoint }}"', config)
        self.assertIn('{{ printf "%s:%s" .username .password | b64enc }}', config)
        self.assertEqual(secret['spec']['dataFrom'], [{'sourceRef': {'generatorRef': {
            'apiVersion': 'generators.external-secrets.io/v1alpha1', 'kind': 'ECRAuthorizationToken', 'name': 'test-app-ecr'}}}])
        self.assertEqual(generator['metadata']['annotations']['argocd.argoproj.io/sync-wave'], '-2')
        self.assertEqual(secret['metadata']['annotations']['argocd.argoproj.io/sync-wave'], '-1')
        named = render({'ecrPullSecret': {'enabled': True, 'region': 'us-east-1', 'generatorName': 'shared-ecr'}})
        self.assertEqual(next(d for d in named if d['kind'] == 'ECRAuthorizationToken')['metadata']['name'], 'shared-ecr')
        with self.assertRaises(subprocess.CalledProcessError):
            render({'ecrPullSecret': {'enabled': True}})

    def test_ecr_pull_secret_renders_in_each_listed_namespace(self):
        def placed(values):
            docs = render({'ecrPullSecret': {'enabled': True, 'region': 'ap-northeast-2', **values}})
            return sorted((d['kind'], d['metadata']['namespace'], d['metadata']['name']) for d in docs
                          if d['kind'] in {'ECRAuthorizationToken', 'ExternalSecret'})
        self.assertEqual(placed({'namespaces': ['sandbox', 'default']}), [
            ('ECRAuthorizationToken', 'default', 'test-app-ecr'), ('ECRAuthorizationToken', 'sandbox', 'test-app-ecr'),
            ('ExternalSecret', 'default', 'ecr-registry'), ('ExternalSecret', 'sandbox', 'ecr-registry')])
        self.assertEqual(placed({'releaseNamespace': False, 'namespaces': ['sandbox']}), [
            ('ECRAuthorizationToken', 'sandbox', 'test-app-ecr'), ('ExternalSecret', 'sandbox', 'ecr-registry')])
        with self.assertRaises(subprocess.CalledProcessError):
            render({'ecrPullSecret': {'enabled': True, 'region': 'ap-northeast-2', 'releaseNamespace': False}})

    def test_extra_external_secrets_write_their_own_secret(self):
        docs = render({'extraExternalSecrets': {
            'test-metrics': {'data': [{'key': '/k8s/demo/metrics-token', 'name': 'token'},
                                      {'key': '2024', 'property': '0', 'name': '1'}]},
            'test-db': {'namespace': 'database', 'refreshInterval': '15m',
                        'target': {'creationPolicy': 'Merge', 'template': {'data': {'DSN': '{{ .password }}'}}},
                        'annotations': {'argocd.argoproj.io/sync-wave': '-2'},
                        'secretStoreRef': {'kind': 'SecretStore', 'name': 'local'},
                        'data': [{'key': '/k8s/demo/db', 'property': 'password', 'name': 'password'}]}}})
        secrets = {d['metadata']['name']: d for d in docs if d['kind'] == 'ExternalSecret'}
        self.assertEqual(set(secrets), {'test-metrics', 'test-db'})
        metrics = secrets['test-metrics']
        self.assertEqual(metrics['metadata']['namespace'], 'default')
        self.assertNotIn('annotations', metrics['metadata'])
        self.assertEqual(metrics['spec'], {
            'refreshInterval': '1h', 'secretStoreRef': {'kind': 'ClusterSecretStore', 'name': 'secrets-manager'},
            'target': {'name': 'test-metrics', 'creationPolicy': 'Owner'},
            'data': [{'secretKey': 'token', 'remoteRef': {'key': '/k8s/demo/metrics-token'}},
                     # Digit-only references stay strings, as the ExternalSecret API requires.
                     {'secretKey': '1', 'remoteRef': {'key': '2024', 'property': '0'}}]})
        db = secrets['test-db']
        self.assertEqual(db['metadata']['namespace'], 'database')
        self.assertEqual(db['metadata']['annotations'], {'argocd.argoproj.io/sync-wave': '-2'})
        self.assertEqual(db['spec']['refreshInterval'], '15m')
        self.assertEqual(db['spec']['secretStoreRef'], {'kind': 'SecretStore', 'name': 'local'})
        # External Secrets, not Helm, renders the target template.
        self.assertEqual(db['spec']['target'], {'name': 'test-db', 'creationPolicy': 'Merge',
                                                'template': {'data': {'DSN': '{{ .password }}'}}})
        self.assertEqual(db['spec']['data'], [{'secretKey': 'password', 'remoteRef': {'key': '/k8s/demo/db', 'property': 'password'}}])
        # The app does not read these Secrets, so they do not restart its Pods.
        deployment = next(d for d in docs if d['kind'] == 'Deployment')
        self.assertNotIn('annotations', deployment['spec']['template']['metadata'])
        with self.assertRaises(subprocess.CalledProcessError):
            render({'extraExternalSecrets': {'empty': {'namespace': 'database'}}})

    def test_jobs_run_the_app_image_with_the_app_pull_secrets(self):
        hook = {'argocd.argoproj.io/hook': 'PreSync', 'argocd.argoproj.io/hook-delete-policy': 'BeforeHookCreation,HookSucceeded'}
        docs = render({'image': {'repository': 'registry.example/app', 'tag': 'v1.2.3'},
                       'imagePullSecrets': [{'name': 'ecr-registry'}],
                       'jobs': {'schemaCheck': {'annotations': hook, 'backoffLimit': 0, 'activeDeadlineSeconds': 300,
                                                'podLabels': {'sidecar.istio.io/inject': 'false'},
                                                'command': ['node', 'scripts/schema-check.mjs'],
                                                'env': [{'name': 'MODE', 'value': 'check'}],
                                                'resources': {'requests': {'cpu': '25m'}}},
                                'bootstrap': {'namespace': 'database', 'image': 'postgres:18', 'imagePullSecrets': [],
                                              'securityContext': {}, 'podSecurityContext': {'fsGroup': 999},
                                              'restartPolicy': 'OnFailure', 'ttlSecondsAfterFinished': 3600,
                                              'containerName': 'psql', 'command': ['sh', '-ec', 'true'],
                                              'volumes': [{'name': 'scripts', 'configMap': {'name': 'bootstrap'}}],
                                              'volumeMounts': [{'name': 'scripts', 'mountPath': '/scripts'}]},
                                'skipped': {'enabled': False, 'command': ['true']}}})
        jobs = {d['metadata']['name']: d for d in docs if d['kind'] == 'Job'}
        self.assertEqual(set(jobs), {'test-app-schema-check', 'test-app-bootstrap'})
        check = jobs['test-app-schema-check']
        self.assertEqual(check['metadata']['namespace'], 'default')
        self.assertEqual(check['metadata']['annotations'], hook)
        self.assertEqual({k: check['spec'][k] for k in ('backoffLimit', 'activeDeadlineSeconds')}, {'backoffLimit': 0, 'activeDeadlineSeconds': 300})
        self.assertNotIn('ttlSecondsAfterFinished', check['spec'])
        pod = check['spec']['template']
        self.assertEqual(pod['metadata'], {'labels': {'sidecar.istio.io/inject': 'false'}})
        self.assertEqual(pod['spec']['restartPolicy'], 'Never')
        self.assertIs(pod['spec']['automountServiceAccountToken'], False)
        self.assertEqual(pod['spec']['imagePullSecrets'], [{'name': 'ecr-registry'}])
        # A Job that runs the app image gets the app container's hardening.
        self.assertEqual(pod['spec']['containers'], [{
            'name': 'schema-check', 'image': 'registry.example/app:v1.2.3',
            'command': ['node', 'scripts/schema-check.mjs'], 'env': [{'name': 'MODE', 'value': 'check'}],
            'resources': {'requests': {'cpu': '25m'}}, 'securityContext': HARDENED}])
        self.assertNotIn('securityContext', pod['spec'])
        bootstrap = jobs['test-app-bootstrap']
        self.assertEqual(bootstrap['metadata']['namespace'], 'database')
        self.assertEqual(bootstrap['spec']['ttlSecondsAfterFinished'], 3600)
        spec = bootstrap['spec']['template']['spec']
        self.assertNotIn('metadata', bootstrap['spec']['template'])
        self.assertNotIn('imagePullSecrets', spec)
        self.assertEqual(spec['restartPolicy'], 'OnFailure')
        self.assertEqual(spec['volumes'], [{'name': 'scripts', 'configMap': {'name': 'bootstrap'}}])
        # An empty securityContext opts a Job out of the app's container settings, for an image that runs as root.
        self.assertEqual(spec['containers'], [{'name': 'psql', 'image': 'postgres:18', 'command': ['sh', '-ec', 'true'],
                                               'volumeMounts': [{'name': 'scripts', 'mountPath': '/scripts'}]}])
        self.assertEqual(spec['securityContext'], {'fsGroup': 999})
        self.assertNotIn('volumes', pod['spec'])
        with self.assertRaises(subprocess.CalledProcessError):
            render({'jobs': {'empty': {'image': 'busybox'}}})
        # Keys that render one Job name fail instead of overwriting each other.
        with self.assertRaises(subprocess.CalledProcessError):
            render({'jobs': {'dbInit': {'command': ['true']}, 'db-init': {'command': ['true']}}})
        long_key = 'a' * 62
        with self.assertRaises(subprocess.CalledProcessError):
            render({'jobs': {long_key + 'b': {'command': ['true']}, long_key + 'c': {'command': ['true']}}})
        job = next(d for d in render({'jobs': {'a' * 64: {'command': ['true']}}}) if d['kind'] == 'Job')
        self.assertLessEqual(len(job['metadata']['name']), 63)
        self.assertEqual(job['spec']['template']['spec']['containers'][0]['name'], 'a' * 63)

    def test_configmap_tpl_evaluates_strings_and_checksums_the_result(self):
        def rendered(capacity, tpl=True):
            docs = render({'capacity': capacity, 'image': {'repository': 'registry.example/app', 'tag': 'v1'},
                           'configmap': {'enabled': True, 'tpl': tpl, 'data': {
                               'SANDBOX_IMAGE': '{{ .Values.image.repository }}:sandbox-{{ .Values.image.tag }}',
                               'CAPACITY': '{{ .Values.capacity }}', 'PORT': 3104}}})
            config = next(d for d in docs if d['kind'] == 'ConfigMap')['data']
            checksum = next(d for d in docs if d['kind'] == 'Deployment')['spec']['template']['metadata']['annotations']['checksum/config']
            return config, checksum
        config, checksum = rendered(8)
        self.assertEqual(config, {'SANDBOX_IMAGE': 'registry.example/app:sandbox-v1', 'CAPACITY': '8', 'PORT': '3104'})
        # A change that only the template sees still restarts the Pods.
        self.assertNotEqual(rendered(32)[1], checksum)
        literal, plain = rendered(8, tpl=False)
        self.assertEqual(literal['CAPACITY'], '{{ .Values.capacity }}')
        self.assertEqual(plain, rendered(32, tpl=False)[1])

    def test_namespace_is_rendered_only_when_the_release_owns_it(self):
        self.assertFalse([d for d in render({}) if d['kind'] == 'Namespace'])
        labels = {'opspresso.com/delivery-tenant': 'true', 'pod-security.kubernetes.io/enforce': 'baseline'}
        namespace = next(d for d in render({'namespace': {'create': True, 'labels': labels}}) if d['kind'] == 'Namespace')
        self.assertEqual(namespace['metadata']['name'], 'default')
        self.assertLessEqual(labels.items(), namespace['metadata']['labels'].items())

    def test_resource_quota_requires_limits(self):
        hard = {'requests.cpu': '4', 'pods': '12'}
        quota = next(d for d in render({'resourceQuota': {'enabled': True, 'hard': hard}}) if d['kind'] == 'ResourceQuota')
        self.assertEqual(quota['spec']['hard'], hard)
        with self.assertRaises(subprocess.CalledProcessError):
            render({'resourceQuota': {'enabled': True}})

    def test_rbac_scope_follows_namespaced(self):
        rules = [{'apiGroups': [''], 'resources': ['configmaps'], 'verbs': ['get']}]
        account = {'serviceAccount': {'create': True}, 'rbac': {'create': True, 'rules': rules}}
        cluster = render(account)
        self.assertEqual({d['kind'] for d in cluster} & {'ClusterRole', 'ClusterRoleBinding', 'Role'}, {'ClusterRole', 'ClusterRoleBinding'})
        account['rbac']['namespaced'] = True
        docs = render(account)
        role = next(d for d in docs if d['kind'] == 'Role')
        binding = next(d for d in docs if d['kind'] == 'RoleBinding')
        self.assertEqual(role['rules'], rules)
        self.assertEqual(binding['roleRef'], {'apiGroup': 'rbac.authorization.k8s.io', 'kind': 'Role', 'name': 'test-app'})
        self.assertEqual(binding['subjects'][0]['name'], 'test-app')
        self.assertNotIn('ClusterRole', {d['kind'] for d in docs})
        with self.assertRaises(subprocess.CalledProcessError):
            render({'rbac': {'create': True, 'rules': rules}})

    def test_pdb_accepts_zero_and_one_budget(self):
        pdb = next(d for d in render({'pdb': {'enabled': True, 'minAvailable': 0}}) if d['kind'] == 'PodDisruptionBudget')
        self.assertEqual(pdb['spec']['minAvailable'], 0)
        pdb = next(d for d in render({'pdb': {'enabled': True}}) if d['kind'] == 'PodDisruptionBudget')
        self.assertEqual(pdb['spec']['maxUnavailable'], 1)
        with self.assertRaises(subprocess.CalledProcessError):
            render({'pdb': {'enabled': True, 'minAvailable': 1, 'maxUnavailable': 1}})

    def test_autoscaling_rejects_inverted_bounds(self):
        metrics = [{'type': 'Resource', 'resource': {'name': 'cpu', 'target': {'type': 'Utilization', 'averageUtilization': 60}}}]
        with self.assertRaises(subprocess.CalledProcessError):
            render({'autoscaling': {'enabled': True, 'minReplicas': 4, 'maxReplicas': 2, 'metrics': metrics}})

    def test_pod_dns_and_priority_are_optional(self):
        dns = {'options': [{'name': 'ndots', 'value': '2'}]}
        pod = next(d for d in render({'dnsConfig': dns, 'priorityClassName': 'high'}) if d['kind'] == 'Deployment')['spec']['template']['spec']
        self.assertEqual(pod['dnsConfig'], dns)
        self.assertEqual(pod['priorityClassName'], 'high')
        pod = next(d for d in render({'priorityClassName': '123'}) if d['kind'] == 'Deployment')['spec']['template']['spec']
        self.assertEqual(pod['priorityClassName'], '123')
        pod = next(d for d in render({}) if d['kind'] == 'Deployment')['spec']['template']['spec']
        self.assertNotIn('dnsConfig', pod)
        self.assertNotIn('priorityClassName', pod)

    def test_config_checksums_follow_only_the_data(self):
        def annotations(values):
            return next(d for d in render(values) if d['kind'] == 'Deployment')['spec']['template']['metadata']['annotations']
        base = {'configmap': {'enabled': True, 'data': {'A': '1'}}, 'secret': {'enabled': True, 'data': {'B': 'Mg=='}}}
        before = annotations(base)
        self.assertEqual(before, annotations({**base, 'additionalLabels': {'team': 'x'}}))
        after = annotations({**base, 'configmap': {'enabled': True, 'data': {'A': '2'}}})
        self.assertNotEqual(before['checksum/config'], after['checksum/config'])
        self.assertEqual(before['checksum/secret'], after['checksum/secret'])

    def test_external_secret_entries_roll_the_pods(self):
        def template(values):
            return next(d for d in render(values) if d['kind'] == 'Deployment')['spec']['template']
        store = {'kind': 'ClusterSecretStore', 'name': 'secrets-manager'}
        base = {'externalSecrets': {'enabled': True, 'secretStoreRef': store,
                                    'data': [{'key': '/app/db-url', 'name': 'DATABASE_URL'}]}}
        before = template(base)['metadata']['annotations']['checksum/external-secrets']
        added = {'externalSecrets': {**base['externalSecrets'], 'data': base['externalSecrets']['data'] + [
            {'key': '/app/metrics-token', 'name': 'METRICS_BEARER_TOKEN'}]}}
        self.assertNotEqual(before, template(added)['metadata']['annotations']['checksum/external-secrets'])
        moved = {'externalSecrets': {**base['externalSecrets'], 'data': [{'key': '/other/db-url', 'name': 'DATABASE_URL'}]}}
        self.assertNotEqual(before, template(moved)['metadata']['annotations']['checksum/external-secrets'])
        # Only the entries count: a refresh setting does not restart the Pods.
        refresh = {'externalSecrets': {**base['externalSecrets'], 'refreshInterval': '5m'}}
        self.assertEqual(before, template(refresh)['metadata']['annotations']['checksum/external-secrets'])
        # Workers hash their own entries.
        worker = {**base, 'workloads': {'worker': {'enabled': True, 'service': {'enabled': False},
                                                   'externalSecrets': {**base['externalSecrets'], 'name': 'worker-secrets'}}}}
        docs = [d for d in render(worker) if d['kind'] == 'Deployment']
        self.assertEqual(len(docs), 2)
        self.assertTrue(all('checksum/external-secrets' in d['spec']['template']['metadata']['annotations'] for d in docs))
        self.assertNotIn('annotations', template({})['metadata'])

if __name__ == '__main__':
    unittest.main()
