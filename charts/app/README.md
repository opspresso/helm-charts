# app

![Version: 3.0.1](https://img.shields.io/badge/Version-3.0.1-informational?style=flat-square) ![Type: application](https://img.shields.io/badge/Type-application-informational?style=flat-square) ![AppVersion: latest](https://img.shields.io/badge/AppVersion-latest-informational?style=flat-square)

One application on Kubernetes: a Deployment, StatefulSet or Argo Rollout with its Service,
routing, scaling, configuration and policies. Each worker of the same release
accepts the same settings and renders its own objects.

## Maintainers

| Name | Email | Url |
| ---- | ------ | --- |
| Jungyoul Yu | <me@nalbam.com> |  |

## Install

```sh
helm repo add opspresso https://opspresso.github.io/helm-charts
helm install my-app opspresso/app -f values.yaml
```

A parent chart declares the chart as a dependency and sets its values under
the dependency name, for example `app:`.

## What the chart renders

Each workload renders these objects with its own settings. A workload is the
main app or one entry in `workloads`.

| Object | Enabled by |
| --- | --- |
| Deployment, StatefulSet or Rollout | `controller.enabled` (default `true`), `controller.kind` |
| Service | `service.enabled` (default `true`) |
| ServiceAccount | `serviceAccount.create` or `irsa.enabled` |
| ClusterRole and ClusterRoleBinding, or Role and RoleBinding | `rbac.create`, `rbac.namespaced` |
| ConfigMap, Secret | `configmap.enabled`, `secret.enabled` |
| ExternalSecret and SecretStore | `externalSecrets.enabled`, `externalSecrets.secretStore.enabled` |
| HTTPRoute, Gateway, BackendTLSPolicy | `routing.httpRoute`, `routing.gateway`, `routing.backendTLSPolicy` |
| Istio Gateway and VirtualService, DestinationRule | `routing.istio`, `destinationRule` |
| Ingress (deprecated) | `routing.ingress` |
| HorizontalPodAutoscaler, PodDisruptionBudget | `autoscaling.enabled`, `pdb.enabled` |
| PersistentVolumeClaim | `persistence.enabled`, `mode: shared`, without `existingClaim` |
| Headless Service | StatefulSet with `controller.statefulSet.headlessService.enabled` |
| ServiceMonitor | `serviceMonitor.enabled` and the `monitoring.coreos.com/v1` API |

The release renders these objects once:

| Object | Enabled by |
| --- | --- |
| Connection test Pod (Helm test hook) of the main app | `service.enabled` |
| NetworkPolicy, ResourceQuota | `networkPolicy.enabled`, `resourceQuota.enabled` |
| ECRAuthorizationToken and ExternalSecret of an ECR pull Secret | `ecrPullSecret.enabled` |
| Other ExternalSecrets, each with its own Secret | `extraExternalSecrets` |
| Jobs, such as an Argo CD hook | `jobs` |
| Namespace | `namespace.create` |
| Other objects | `raw.enabled` |

The chart stops rendering with an error when values conflict. Examples:
`BlueGreen` with a Deployment, autoscaling without metrics, a PDB with both
budgets, `rbac.create` without a ServiceAccount, or two workloads with the
same fullname or the same object.

## StatefulSet

Set `controller.kind: StatefulSet` for stable Pod ordinals and storage identity.
The same Pod template powers all three controllers, including probes, sidecars,
secrets, scheduling and worker settings. Deployment remains the default.
Unsupported controller names fail validation instead of rendering a Deployment.

```yaml
controller:
  kind: StatefulSet
  statefulSet:
    podManagementPolicy: OrderedReady
    updateStrategy:
      type: RollingUpdate
replicaCount: 3
persistence:
  enabled: true
  mode: perReplica
  size: 20Gi
  storageClassName: gp3
  mountPath: /data
```

This creates one `data-<fullname>-<ordinal>` PVC per Pod. The claims survive
scale-down and StatefulSet deletion by default. The application must implement
its own replication: setting three replicas does not turn a single-node database
into a cluster. Backups remain an application and storage responsibility.

The client Service keeps its existing name. A separate `<fullname>-headless`
Service governs Pod DNS. Set `headlessService.publishNotReadyAddresses: true`
only when peer discovery must work before readiness. With `service.enabled: false`,
the governing Service still provides DNS and has no ports. To use an existing
headless Service, set `serviceName` and `headlessService.enabled: false`; the caller
must maintain its selectors and namespace.

### Storage contracts

| Mode | Behavior |
| --- | --- |
| `persistence.mode: shared` (default) | Preserves the existing standalone PVC or `existingClaim` behavior. |
| `persistence.mode: perReplica` | StatefulSet only. Creates the `data` claim template using the existing size, class, access modes and selector settings. Requires persistence enabled and no existingClaim. |
| `controller.statefulSet.volumeClaimTemplates` | Additional structured Kubernetes PVC templates. Mount their names with `extraVolumeMounts`; do not add the same names to `extraVolumes`. |

Shared ReadWriteOnce or ReadWriteOncePod storage must use a single StatefulSet
replica. For multiple replicas use per-replica claims, or explicitly configure
storage that supports shared access and an application that can safely use it.
Existing claim access modes must match the values: Helm cannot inspect the claim
when rendering offline.

`persistentVolumeClaimRetentionPolicy` accepts `whenDeleted` and `whenScaled`,
each `Retain` or `Delete`. Empty values use Kubernetes' Retain defaults. This policy
applies only to claim templates. The chart rejects a retention policy when there
are no claim templates; it cannot manage an existing or chart-owned standalone PVC. Explicit retention policy requires Kubernetes support (stable in 1.32).
`Delete` can delete both claims and their backing volumes; opt in only deliberately.

### Updates and migration

StatefulSet uses `controller.statefulSet.updateStrategy`, not Deployment's
`controller.strategy`. `RollingUpdate` supports a non-negative `partition`;
`OnDelete` changes the template but requires an operator to delete Pods to apply it.
Do not carry `Recreate`, `BlueGreen` or `Canary` overrides into a StatefulSet.
HPA targets the StatefulSet and owns replicas when enabled. Scaling does not imply
application-level rebalance or safe membership changes.

Changing a controller kind is a migration, not a rolling Helm upgrade. Before
moving a single-instance Deployment to StatefulSet with its current PVC:

1. Back up the application and record the PVC name, UID and reclaim policy.
2. Disable autoscaling, set `replicaCount: 0`, apply it and wait for every old Pod
   to terminate. Confirm no writer still mounts the volume.
3. Keep the release name, namespace, fullname and `persistence.mode: shared`.
   Preserve the existing PVC ownership: keep a chart-created PVC chart-created;
   keep `existingClaim` if it was already external. Change the controller kind,
   remove Deployment strategy overrides and restore one replica.
4. Verify the same PVC UID, stored data, readiness and client Service routing.
   A rollback also requires stopping the current controller before starting the old one.

Switching `shared` to `perReplica` does **not** migrate data. It removes the
standalone PVC from Helm's manifest and can delete that PVC and its volume.
Do not switch storage mode in place. Use a separately planned backup/restore or
copy migration. StatefulSet `serviceName`, `podManagementPolicy` and claim-template
changes are immutable in normal upgrades. Expanding a claim template is not a PVC
resize procedure; resize existing claims through the storage provider's supported
procedure and plan any controller recreation separately. Do not use force upgrade
or forced Pod deletion to bypass these boundaries.

### StatefulSet options

| Key under `controller.statefulSet` | Default | Meaning |
| --- | --- | --- |
| `serviceName` | empty | Generated governing Service name; explicit name for an external Service. |
| `headlessService.enabled` | `true` | Render the governing Service. |
| `headlessService.publishNotReadyAddresses` | `false` | Publish peer addresses before readiness. |
| `headlessService.annotations` | `{}` | Governing Service annotations. |
| `podManagementPolicy` | `OrderedReady` | `OrderedReady` or `Parallel`. |
| `minReadySeconds` | `0` | Time a ready Pod must remain available. |
| `updateStrategy` | `{type: RollingUpdate}` | `RollingUpdate` with optional partition, or `OnDelete`. |
| `persistentVolumeClaimRetentionPolicy` | `{}` | Optional `whenDeleted`/`whenScaled`; defaults retain data. |
| `volumeClaimTemplates` | `[]` | Additional per-Pod claims with metadata.name and PVC spec. |

A StatefulSet fullname has at most 52 characters. Each Pod gets the label
`controller-revision-hash=<fullname>-<hash>`, the hash has up to 10 characters,
and a label value has at most 63. The headless Service carries
`app.kubernetes.io/component: headless`, and the ServiceMonitor excludes it, so
Prometheus scrapes each Pod once, through the client Service.

## Validation

```sh
helm dependency build charts/app
python -m unittest discover -s tests
helm lint charts/app --strict
```

The live lifecycle test uses only a disposable kind cluster named
`app-statefulset-test`. Pass its dedicated kubeconfig:

```sh
KUBECONFIG=/path/to/kind-config python tests/statefulset_lifecycle.py
```

It checks ordinal DNS, distinct PVCs, persistence after Pod replacement and
scale-down, partitioned updates, OnDelete, uninstall retention and a stopped
Deployment-to-StatefulSet migration. CI runs the same test on pull requests.

## HTTPRoute rules

By default the HTTPRoute has one rule: `routing.path` to the app Service.
`routing.httpRoute.rules` replaces it with a list of rules, for example a path
with its own filters before a catch-all rule. A rule without `matches` gets the
`routing.path` match, and a rule without `backendRefs` gets the app Service.
`matches: []` matches every request. Other rule fields, such as `filters` and
`timeouts`, pass through unchanged. The Istio VirtualService and the Ingress
ignore `rules` and keep the single `routing.path`.

```yaml
routing:
  hosts: [nexus.example.com]
  httpRoute:
    enabled: true
    rules:
      # Clients sign in to the app itself: remove the header that the gateway sets.
      - matches:
          - path: {type: PathPrefix, value: /repository/}
        filters:
          - type: RequestHeaderModifier
            requestHeaderModifier:
              remove: [X-Auth-Request-Preferred-Username]
      - {} # routing.path to the app Service
```

## Configuration and secrets

Each enabled source is added to the container `envFrom` in this order:
`configmap`, `secret`, `externalSecrets`, `additionalConfigmap`,
`additionalSecret`. `configmap` and `secret` render their object and its
reference only when `data` is not empty. A nonempty `envFrom` replaces all
generated references and keeps the given order.

`externalSecrets` reads from the `secretStoreRef` store by default. To read
with credentials of this release only, enable `externalSecrets.secretStore`.
The chart then renders a namespaced SecretStore and the ExternalSecret reads
from it. `secretStore.provider` and `dataFrom` are Helm templates, so they can
refer to other values:

```yaml
externalSecrets:
  enabled: true
  name: app-env
  refreshInterval: 5m
  secretStore:
    enabled: true
    provider:
      aws:
        service: SecretsManager
        region: ap-northeast-2
        role: '{{ .Values.secretsRoleArn }}'
  dataFrom:
    - find:
        path: '{{ printf "/apps/%s/" .Release.Namespace }}'
        name:
          regexp: ".*"
      rewrite:
        - regexp:
            source: '{{ printf "^/apps/%s/" .Release.Namespace }}'
            target: ""
  # A find that matches no keys creates no Secret. The Pods still start.
  optional: true
```

Argo CD sync waves order the objects: SecretStore `-2`, then ConfigMap, Secret
and ExternalSecret `-1`, then the workload.

`configmap.tpl: true` evaluates each string value of `configmap.data` as a Helm
template against the final values. Use it for a value derived from other
values, such as the image of a companion Pod that the app starts.
`checksum/config` then hashes the evaluated values. Without `tpl`, a value is
written as given:

```yaml
configmap:
  enabled: true
  tpl: true
  data:
    SANDBOX_IMAGE: '{{ .Values.image.repository }}:sandbox-{{ .Values.image.tag }}'
```

`extraExternalSecrets` renders other ExternalSecrets. Each key names an
ExternalSecret and the Secret it writes. The app does not read these Secrets
through `envFrom`, and they do not restart the Pods: use them for a Secret that
another component reads, such as a Prometheus scrape token, or for a Secret in
another namespace. `data` entries take the fields of `externalSecrets.data`,
`secretStoreRef` defaults to `externalSecrets.secretStoreRef`, and `target` adds
ExternalSecret `spec.target` fields such as a template:

```yaml
extraExternalSecrets:
  my-app-metrics:
    data:
      - key: /k8s/demo/my-app/metrics-token
        name: token
```

## Amazon ECR pull Secret

`ecrPullSecret` renders an External Secrets Operator `ECRAuthorizationToken`
generator and an ExternalSecret that writes its token as the
`kubernetes.io/dockerconfigjson` Secret `ecrPullSecret.name`. External Secrets
refreshes the token every `refreshInterval`; an ECR token expires after 12 hours.
The generator authenticates with the credentials of the External Secrets
controller, so that identity needs `ecr:GetAuthorizationToken`. List the Secret
in `imagePullSecrets`:

```yaml
ecrPullSecret:
  enabled: true
  region: ap-northeast-2
imagePullSecrets:
  - name: ecr-registry
```

`ecrPullSecret.namespaces` renders the same Secret in other namespaces, for
example the namespace where the app starts its own Pods. Each namespace gets its
own generator with the same name. `releaseNamespace: false` omits the copy in
the release namespace.

## Jobs

`jobs` renders one Job per key, named `<fullname>-<key in kebab-case>`. The
container runs the app image and the Pod uses the app `imagePullSecrets`, unless
the Job sets `image` or `imagePullSecrets`. The container uses the app
`securityContext` and the Pod the app `podSecurityContext`, unless the Job sets
`securityContext` or `podSecurityContext`; `{}` renders none. A Job with another
image that runs as root, such as `postgres`, sets its own. The Pod does not mount a
ServiceAccount token, and `restartPolicy` defaults to `Never`. `volumes` and
`volumeMounts` mount, for example, a ConfigMap with a script. Argo CD hook
annotations make a Job run at each sync; `enabled: false` omits a Job:

```yaml
jobs:
  schema-check:
    annotations:
      argocd.argoproj.io/hook: PreSync
      argocd.argoproj.io/hook-delete-policy: BeforeHookCreation,HookSucceeded
    backoffLimit: 2
    activeDeadlineSeconds: 300
    command: [node, scripts/schema-check.mjs]
```

## Network and namespace policies

`networkPolicy` selects every Pod of the release with the
`app.kubernetes.io/instance` label: the main app and its workers. A worker in
another namespace (`namespaceOverride`) stops the render, because the policy
exists only in the release namespace. Each
direction in `policyTypes` denies all traffic except its rules. A direction
without rules therefore denies all traffic in that direction. Rules for a
direction that is not in `policyTypes` stop the render.

```yaml
networkPolicy:
  enabled: true
  policyTypes: [Ingress, Egress]
  ingress:
    - from:
        - namespaceSelector:
            matchLabels:
              kubernetes.io/metadata.name: istio-system
  egress:
    - to:
        - namespaceSelector:
            matchLabels:
              kubernetes.io/metadata.name: kube-system
      ports:
        - {protocol: UDP, port: 53}
        - {protocol: TCP, port: 53}
```

`networkPolicy.appPort` writes the common first rule: who may reach the app
port `service.targetPort` over `service.protocol`. `sameNamespace` admits every Pod of the release
namespace, `from` adds NetworkPolicyPeer objects, and `namespaces` adds one
namespaceSelector per namespace name. When any of them is set, the chart renders
this rule before the rules in `ingress`. A cluster values file can then replace
only `from` and keep the other lists, because Helm replaces a list but merges a
map.

```yaml
networkPolicy:
  enabled: true
  appPort:
    sameNamespace: true
    from:
      - namespaceSelector:
          matchLabels:
            kubernetes.io/metadata.name: istio-system
    namespaces: [agent-studio, agent-forge]
  ingress:
    - from:
        - namespaceSelector:
            matchLabels:
              kubernetes.io/metadata.name: addon-prometheus
      ports:
        - {protocol: TCP, port: 15090}
```

`resourceQuota` bounds the whole namespace. Kubernetes enforces every quota of
a namespace, so enable it in one release per namespace.

`namespace.create` renders the release namespace with `namespace.labels`. Use it
when the release owns its namespace: Argo CD then deletes the namespace, and
everything in it, with the Application. A namespace from the Argo CD
`CreateNamespace` sync option stays after its Application is deleted. Enable it
in one release per namespace.

## Workers

Declare extra workloads in `workloads.<key>`, for example a queue consumer or a
scheduler. A worker accepts the same settings as the main app and renders its
own objects: an HPA, a PDB, a ConfigMap, a ServiceAccount and so on. Each worker
starts from `workloadDefaults`. It does not inherit the probes, scaling,
identity, credentials or `securityContext` of the main app.

- **Name**: the worker fullname is `<main fullname>-<key in kebab-case>`. Set
  `fullnameOverride` or `nameOverride` to change it. Two workloads with the same
  fullname stop the render. Two workloads that render the same object, for
  example through one `externalSecrets.name`, also stop the render.
- **Service**: `service.enabled` defaults to `true`. Set it to `false` for a
  worker that receives no traffic. This omits the Service and the default
  container port. Explicit `extraPorts` remain available.
- **Shared values**: the optional `overrides` YAML template is evaluated
  against the final values of the main app, after the merge. Use it to reuse
  the image or other main app values without duplicating a GitOps image tag.
- **Shared configuration**: a worker that reads the ConfigMap or Secret of the
  main app references it in `envFrom` or `additionalConfigmap`. A worker
  `configmap` renders a separate ConfigMap for that worker.
- `enabled: false` omits a worker. At the root, it omits the main app, and the
  workers still render.

```yaml
workloads:
  worker:
    service:
      enabled: false
    command: [node, worker.js]
    additionalConfigmap:
      enabled: true
      names: [my-app-app]
    overrides: |
      image: {{ toYaml .Values.image | nindent 2 }}
```

With the release name `my-app` and the chart name `app`, the main fullname is
`my-app-app`. This example renders the Deployment `my-app-app-worker`, which
reads the ConfigMap `my-app-app` of the main app. That ConfigMap exists only
when the main app sets `configmap.enabled: true` and nonempty `configmap.data`.

## Upgrade from v1

v2.0.0 changes these contracts:

- A worker renders every object that its settings enable, not only the
  Deployment. Review worker values that enable `pdb`, `autoscaling`,
  `configmap`, `secret`, `externalSecrets`, `serviceAccount`, `rbac`,
  `persistence`, `serviceMonitor` or a route.
- A worker without `fullnameOverride` or `nameOverride` is named
  `<main fullname>-<key>`. In v1 it used the fullname of the main app.
- The `restartPolicy` value is removed. Deployments and Rollouts accept only
  `Always`, which is the Kubernetes default.
- `routing.pathType` accepts only `Prefix` or `Exact`.
- The Istio VirtualService matches `routing.path`. `Prefix` matches whole path
  elements: `/api` matches `/api` and `/api/...`, not `/apix`.

## Upgrade to v3.0.0

v3.0.0 changes these defaults:

- **Container security context.** Every workload container and every Job
  container gets `allowPrivilegeEscalation: false`, `capabilities.drop: [ALL]`,
  `runAsNonRoot: true` and `seccompProfile.type: RuntimeDefault`. The Pod
  security context stays empty, so injected root containers such as
  `istio-init` still start.
  - The kubelet checks `runAsNonRoot` against the image user. An image that runs
    as root (no `USER`, or `USER root`) does not start. An image that names its
    user (`USER app`, `USER node`) does not start either, because the kubelet
    cannot tell that a name is not root. Set `securityContext.runAsUser` (and
    `runAsGroup`) to the numeric IDs of the image user.
  - Set them for each worker in `workloads` too. A worker starts from
    `workloadDefaults`, which carry the hardened default, and not from the
    main app values. A worker that runs the app image can copy them:

    ```yaml
    workloads:
      worker:
        overrides: |
          image: {{ toYaml .Values.image | nindent 2 }}
          securityContext: {{ toYaml .Values.securityContext | nindent 2 }}
    ```

    Jobs use the main app `securityContext` unless they set their own.
  - When the cluster and its container runtime report it, a running container
    shows its user IDs in the Pod status:
    `kubectl get pod <pod> -o jsonpath='{.status.containerStatuses[*].user.linux}'`.
    Otherwise read them from the image's `/etc/passwd`.
  - Check each image before the upgrade: `docker image inspect -f '{{.Config.User}}' <image>`
    gives the user, and the image's `/etc/passwd` gives its ID.
  - To keep an image that must run as root, set `securityContext.runAsNonRoot: false`.
    Do not use `null`: a null in a wrapper chart's own `values.yaml` does not
    remove a key of this default.
    For a Job with such an image, set the Job `securityContext`.
  - `capabilities.drop: [ALL]` removes every Linux capability. Review an image
    that needs one, for example to bind a port below 1024 or to change file
    ownership at start.
- **BackendTLSPolicy.** `routing.backendTLSPolicy.targetRefs` defaults to the
  app Service, and `validation` has no default. The render fails without
  `validation.hostname` and one of `caCertificateRefs` or
  `wellKnownCACertificates`. The old default did not pass the
  `gateway.networking.k8s.io/v1` schema.
- **Istio Gateway port.** The Gateway listener uses
  `routing.istio.gateway.port` (default `80`), not `service.port`. The
  VirtualService still routes to `service.port`.
- **StatefulSet name.** A StatefulSet fullname of 53 or more characters fails
  the render. Such a StatefulSet could not create its Pods.
- **ServiceMonitor.** The selector excludes `app.kubernetes.io/component: headless`.
  An app whose `additionalLabels` set that label to `headless` is no longer
  scraped.
- **Generated envFrom.** `configmap` and `secret` add an `envFrom` reference
  only when their `data` is not empty, as the objects themselves render.

## Upgrade to v2.8.0

v2.8.0 changes the default `externalSecrets.secretStoreRef` from the
`parameter-store` ClusterSecretStore to `secrets-manager`.

1. Before the upgrade, make sure each remote key exists in AWS Secrets Manager
   under the same name, or set `externalSecrets.secretStoreRef` explicitly.
2. After the upgrade, wait until the ExternalSecret is `Ready` with the new
   store.
3. Restart the workloads that read the Secret. The Pod checksum covers only
   `externalSecrets.data` and `externalSecrets.dataFrom`, so a store change
   alone does not restart running Pods, and they keep the values they loaded
   from the earlier store.

## Other resources

Use a chart setting when one exists: `networkPolicy`, `ecrPullSecret`,
`extraExternalSecrets`, `jobs` and `configmap.tpl` cover objects that wrapper
charts otherwise write by hand. For other objects, set `raw.enabled: true`
to use the bundled opspresso/raw dependency (a copy of the archived incubator/raw). `raw.resources` and
`raw.templates` keep their upstream behavior. `raw.parentTemplates` is a list
of YAML template strings evaluated against the main app values. A string can
contain several documents and conditions. Empty documents are omitted, and
malformed YAML stops the render. A wrapper chart therefore needs no templates
of its own and keeps one image and configuration source.
Declare an object that reads no values in `raw.resources`: an editor checks
it as YAML. Use `raw.parentTemplates` only for an object that reads the app
values or helpers and that no chart setting renders.

`podAnnotations` is evaluated as a Helm template against the final app values.
It can checksum inputs of `raw.parentTemplates`, so a change to those objects
restarts the app. Use only trusted, operator-owned values: escape literal
template delimiters with Helm template syntax.

`checksum/external-secrets` hashes `externalSecrets.data` and `dataFrom`, so an added, removed or moved
variable restarts the Pods. Helm never sees the values: a value rotated in the store reaches the Pods only on their
next restart.

`serviceMonitor.endpoints` keeps all supplied Prometheus Operator endpoint
fields, including authorization, TLS settings and relabeling.

## Test

Run the rendering contracts with Helm and PyYAML installed:

```sh
helm repo add opspresso https://opspresso.github.io/helm-charts
helm dependency build charts/app
python3 -m unittest discover -s tests -v
```

## Values

`workloadDefaults` holds the settings of one workload; the chart copies them to
the root, and every worker starts from them. The copy happens before Helm merges
user values, so a user override of `workloadDefaults.*` changes only the
workers. Set the main app values at the root. Keys in **Release Resources**
apply once per release.

### Chart Identity

| Key | Default | Description |
| --- | --- | --- |
| `enabled` | `true` | Set `false` to omit every object of this workload. |
| `nameOverride` | `""` | Replaces the chart name in the fullname. |
| `fullnameOverride` | `""` | Name of every rendered object. |
| `namespaceOverride` | `""` | Namespace of the rendered objects. Defaults to the release namespace. |
| `additionalLabels` | `{}` | Labels added to every object and Pod. |

### Controller

| Key | Default | Description |
| --- | --- | --- |
| `controller.enabled` | `true` | Set `false` to omit only the controller of this workload. |
| `controller.annotations` | `{}` | Annotations of the controller object. |
| `controller.kind` | `"Deployment"` | `Deployment`, `StatefulSet` or `Rollout` (Argo Rollouts). |
| `controller.strategy.type` | `"RollingUpdate"` | `RollingUpdate`. `BlueGreen` and `Canary` require kind `Rollout`. |
| `controller.strategy.rollingUpdate` | `{"maxSurge":"25%","maxUnavailable":0}` | Rolling update limits. A Rollout uses them as its canary limits. |
| `controller.strategy.blueGreen` | `{"autoPromotionEnabled":true,"autoPromotionSeconds":60}` | Rollout blue-green settings. The Service is the active Service. |
| `controller.strategy.canary.steps` | `[]` | Rollout canary steps. `Canary` requires at least one. |
| `replicaCount` | `1` | Replica count. Ignored when `autoscaling.enabled` is `true`. |
| `revisionHistoryLimit` | `3` | Old ReplicaSets to keep. |

### Container Image

| Key | Default | Description |
| --- | --- | --- |
| `image.reference` | `""` | Complete image reference, for example with a digest. Overrides `repository` and `tag`. |
| `image.repository` | `"nginx"` | Image repository. |
| `image.tag` | `""` | Image tag. Defaults to the chart `appVersion`. |
| `image.pullPolicy` | `"IfNotPresent"` | Image pull policy. |
| `imagePullSecrets` | `[]` | Pull Secrets of the Pod. |

### Container Spec

| Key | Default | Description |
| --- | --- | --- |
| `containerName` | `"app"` | Name of the main container. |
| `command` | `[]` | Container command. |
| `args` | `[]` | Container arguments. |
| `env` | `[]` | Container environment variables. |
| `envFrom` | `[]` | When set, replaces the generated ConfigMap and Secret references. |
| `extraPorts` | `[]` | Container ports in addition to the Service port. |
| `startupProbe` | `{}` | Startup probe. |
| `readinessProbe` | `{}` | Readiness probe. |
| `livenessProbe` | `{}` | Liveness probe. |
| `resources` | `{}` | Container resources. Also gives the connection test Pod small fixed resources. |
| `securityContext` | `{"allowPrivilegeEscalation":false,"capabilities":{"drop":["ALL"]},"runAsNonRoot":true,"seccompProfile":{"type":"RuntimeDefault"}}` | Container security context. Keys merge with the default; set the opposite value to relax one, such as `runAsNonRoot: false`. An image with a named user needs a numeric `runAsUser`. See [Upgrade to v3.0.0](#upgrade-to-v300). |
| `lifecycle` | `{}` | Container lifecycle hooks. |

### Init & Sidecar Containers

| Key | Default | Description |
| --- | --- | --- |
| `initContainers` | `[]` | Init containers. |
| `sidecars` | `[]` | Containers after the main container. |

### Configuration & Secrets

| Key | Default | Description |
| --- | --- | --- |
| `configmap` | `{"enabled":false,"data":{}}` | ConfigMap `<fullname>`. A change restarts the Pods. `tpl: true` evaluates string values as Helm templates. |
| `secret` | `{"enabled":false,"data":{}}` | Secret `<fullname>` with base64 values. A change restarts the Pods. |
| `additionalConfigmap` | `{"enabled":false,"names":[]}` | Existing ConfigMaps to add to `envFrom`. |
| `additionalSecret` | `{"enabled":false,"names":[]}` | Existing Secrets to add to `envFrom`. |
| `externalSecrets.enabled` | `false` | Renders an ExternalSecret and adds its Secret to `envFrom`. |
| `externalSecrets.name` | `""` | ExternalSecret and target Secret name. Defaults to `<fullname>-external`. |
| `externalSecrets.refreshInterval` | `"1h"` | Refresh interval. |
| `externalSecrets.annotations` | `{}` | ExternalSecret annotations. Change `force-sync` to refresh the Secret immediately. |
| `externalSecrets.secretStoreRef` | `{"kind":"ClusterSecretStore","name":"secrets-manager"}` | Store to read when `secretStore.enabled` is `false`. |
| `externalSecrets.secretStore.enabled` | `false` | Renders a namespaced SecretStore and reads from it. |
| `externalSecrets.secretStore.name` | `""` | SecretStore name. Defaults to the fullname. |
| `externalSecrets.secretStore.provider` | `{}` | SecretStore `spec.provider`. Evaluated as a template. Required when enabled. |
| `externalSecrets.data` | `[]` | Remote values: `key`, Secret key `name` and optional `property`. A change restarts the Pods. |
| `externalSecrets.dataFrom` | `[]` | ExternalSecret `spec.dataFrom`. Evaluated as a template. A change restarts the Pods. |
| `externalSecrets.deletionPolicy` | `""` | Target `deletionPolicy` when the store returns no values. Empty keeps the External Secrets default `Retain`. `Delete` removes the Secret; set `optional: true` with it. |
| `externalSecrets.optional` | `false` | Marks the `envFrom` reference optional, for a `dataFrom` that can match no keys. |

### Pod Metadata & Spec

| Key | Default | Description |
| --- | --- | --- |
| `podLabels` | `{}` | Pod labels. |
| `podAnnotations` | `{}` | Pod annotations. Evaluated as a template against the final values. |
| `automountServiceAccountToken` | `null` | `null` keeps the Kubernetes default. `true` or `false` is rendered. |
| `podSecurityContext` | `{}` | Pod security context. |
| `priorityClassName` | `""` | PriorityClass of the Pod. |
| `dnsPolicy` | `"ClusterFirst"` | DNS policy. |
| `dnsConfig` | `{}` | DNS configuration, for example `ndots`. |
| `terminationGracePeriodSeconds` | `30` | Termination grace period. |

### Storage

| Key | Default | Description |
| --- | --- | --- |
| `persistence` | `{"enabled":false,"accessModes":["ReadWriteOnce"],"size":"10Gi","mountPath":"/data"}` | PVC `<fullname>` mounted at `mountPath`. `existingClaim` uses a PVC that exists. The chart refuses more than one replica with a new `ReadWriteOnce` claim: only Pods on one node can mount it. `ReadWriteOncePod` limits the claim to one Pod. |
| `extraVolumes` | `[]` | Pod volumes. |
| `extraVolumeMounts` | `[]` | Main container volume mounts. |

### Scheduling

| Key | Default | Description |
| --- | --- | --- |
| `nodeSelector` | `{}` | Node selector. |
| `tolerations` | `[]` | Tolerations. |
| `affinity` | `{}` | Affinity. |
| `podAntiAffinity` | `{}` | Preferred anti-affinity between Pods of this workload (`topologyKey`). Do not combine with `affinity.podAntiAffinity`. |
| `topologySpreadConstraints` | `[]` | Topology spread constraints. |

### ServiceAccount, RBAC & IAM

| Key | Default | Description |
| --- | --- | --- |
| `serviceAccount.create` | `false` | Renders the ServiceAccount. |
| `serviceAccount.annotations` | `{}` | ServiceAccount annotations. |
| `serviceAccount.name` | `""` | ServiceAccount name. Defaults to the fullname when created, otherwise `default`. |
| `rbac.create` | `false` | Grants `rules` to the ServiceAccount. Requires a ServiceAccount. |
| `rbac.namespaced` | `false` | `false`: ClusterRole and ClusterRoleBinding. `true`: Role and RoleBinding in the namespace. |
| `rbac.rules` | `[]` | RBAC rules. |
| `irsa.enabled` | `false` | Renders the ServiceAccount with the IRSA role annotation. |
| `irsa.roleArn` | `""` | IAM role ARN. |

### Service & Networking

| Key | Default | Description |
| --- | --- | --- |
| `service.enabled` | `true` | Renders the Service and the container port. For the main app, also the connection test. |
| `service.type` | `"ClusterIP"` | Service type. |
| `service.name` | `"http"` | Port name of the Service and the container. |
| `service.port` | `80` | Service port. |
| `service.targetPort` | `3000` | Container port. |
| `service.protocol` | `"TCP"` | Port protocol. |
| `service.extraPorts` | `[]` | Service ports in addition to the main port. Declare each `targetPort` in `extraPorts`. |
| `service.annotations` | `{}` | Service annotations. |
| `routing.hosts` | `["sample.domain.com"]` | Hosts of every enabled route. |
| `routing.path` | `"/"` | Route path. |
| `routing.pathType` | `"Prefix"` | `Prefix` or `Exact`. `Prefix` becomes `PathPrefix` in an HTTPRoute. |
| `routing.ingress` | `{"enabled":false,"className":"","annotations":{},"tls":[]}` | Ingress. Deprecated: use `httpRoute`. |
| `routing.istio` | `{"enabled":false,"annotations":{},"gateway":{"selector":{"istio":"default-ingress-gateway"},"port":80}}` | Istio Gateway and VirtualService. `gateway.port` is the HTTP listener port of the ingress gateway; the VirtualService routes to `service.port`. |
| `routing.httpRoute` | `{"enabled":false,"annotations":{},"parentRefs":[{"name":"infra-gateway","namespace":"istio-system"}],"rules":[]}` | Gateway API HTTPRoute attached to `parentRefs`. `rules` replaces the single `routing.path` rule; see [HTTPRoute rules](#httproute-rules). |
| `routing.gateway` | `{"enabled":false,"annotations":{},"name":"","className":"traefik","listeners":[{"name":"https","protocol":"HTTPS","port":443,"tls":{"mode":"Terminate","certificateRefs":[]},"allowedRoutes":{"namespaces":{"from":"Same"}}}]}` | Gateway API Gateway owned by this release. |
| `routing.backendTLSPolicy` | `{"enabled":false,"annotations":{},"targetRefs":[],"validation":{}}` | Gateway API BackendTLSPolicy (`gateway.networking.k8s.io/v1`). Requires `httpRoute.enabled`, `validation.hostname` and one of `validation.caCertificateRefs` or `validation.wellKnownCACertificates`. Empty `targetRefs` targets the app Service. |
| `destinationRule` | `{"enabled":false,"annotations":{},"trafficPolicy":{}}` | Istio DestinationRule for in-mesh callers. Requires `trafficPolicy`. Renders no TLS settings. |

### Scaling & Availability

| Key | Default | Description |
| --- | --- | --- |
| `autoscaling` | `{"enabled":false,"minReplicas":1,"maxReplicas":6,"behavior":{},"metrics":[]}` | HorizontalPodAutoscaler. Requires a metric and `minReplicas` <= `maxReplicas`. |
| `pdb` | `{"enabled":false}` | PodDisruptionBudget. Set `minAvailable` or `maxUnavailable`, not both. The default is `maxUnavailable: 1`. |

### Monitoring

| Key | Default | Description |
| --- | --- | --- |
| `serviceMonitor` | `{"enabled":false,"labels":{"release":"prometheus-operator"},"endpoints":[{"interval":"10s","path":"/metrics","port":"http"}]}` | Prometheus Operator ServiceMonitor. Rendered only when the cluster serves `monitoring.coreos.com/v1`. Selects the client Service, not a StatefulSet headless Service. |

### Release Resources

| Key | Default | Description |
| --- | --- | --- |
| `workloads` | `{}` | Extra workloads, each with its own objects. See [Workers](#workers). |
| `networkPolicy.enabled` | `false` | Renders a NetworkPolicy for every Pod of the release. |
| `networkPolicy.policyTypes` | `["Ingress"]` | Directions to restrict: `Ingress`, `Egress`. |
| `networkPolicy.appPort.sameNamespace` | `false` | Admits every Pod of the release namespace to `service.targetPort`. |
| `networkPolicy.appPort.from` | `[]` | NetworkPolicyPeer objects admitted to `service.targetPort`. |
| `networkPolicy.appPort.namespaces` | `[]` | Namespace names admitted to `service.targetPort`. |
| `networkPolicy.ingress` | `[]` | Allowed ingress rules, after the `appPort` rule. |
| `networkPolicy.egress` | `[]` | Allowed egress rules. |
| `ecrPullSecret.enabled` | `false` | Renders an ECR pull Secret. See [Amazon ECR pull Secret](#amazon-ecr-pull-secret). |
| `ecrPullSecret.name` | `ecr-registry` | Name of the Secret and the ExternalSecret. |
| `ecrPullSecret.generatorName` | `""` | Name of the ECRAuthorizationToken. Defaults to `<fullname>-ecr`. |
| `ecrPullSecret.region` | `""` | AWS region of the registry. Required when enabled. |
| `ecrPullSecret.refreshInterval` | `1h` | Refresh interval of the ExternalSecret. |
| `ecrPullSecret.releaseNamespace` | `true` | Renders the Secret in the release namespace. |
| `ecrPullSecret.namespaces` | `[]` | Other namespaces that get the same Secret. |
| `extraExternalSecrets` | `{}` | Other ExternalSecrets by name. See [Configuration and secrets](#configuration-and-secrets). |
| `jobs` | `{}` | Jobs by key. See [Jobs](#jobs). |
| `namespace.create` | `false` | Renders the release namespace as an object of this release. |
| `namespace.labels` | `{}` | Labels of that namespace. |
| `resourceQuota.enabled` | `false` | Renders a ResourceQuota for the namespace. |
| `resourceQuota.hard` | `{}` | Quota limits. Required when enabled. |
| `raw.enabled` | `false` | Renders other objects with opspresso/raw. |
| `raw.parentTemplates` | `[]` | YAML templates evaluated against the final app values. See [Other resources](#other-resources). |
