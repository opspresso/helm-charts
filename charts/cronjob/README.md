# cronjob

![Version: 2.0.0](https://img.shields.io/badge/Version-2.0.0-informational?style=flat-square) ![Type: application](https://img.shields.io/badge/Type-application-informational?style=flat-square) ![AppVersion: latest](https://img.shields.io/badge/AppVersion-latest-informational?style=flat-square)

A Helm chart for Kubernetes CronJob and Argo Workflows CronWorkflow

## Upgrade to 2.0.0

- `rbac.create` requires `serviceAccount.create` or `serviceAccount.name`. Without one, the ClusterRole went to the
  namespace's `default` ServiceAccount, which every Pod without its own ServiceAccount uses.
- The ClusterRole and ClusterRoleBinding are named `<namespace>-<fullname>`, so two namespaces with the same release
  name no longer render the same cluster-scoped names. Upgrading replaces the objects of the earlier name.
- `0` is rendered as given: `successfulJobsHistoryLimit`, `failedJobsHistoryLimit`, `backoffLimit`,
  `ttlSecondsAfterFinished` and `cronWorkflow.ttlSecondsAfterSuccess`/`Failure`. Earlier versions replaced `0` with a
  default or left the field out.
- `configmap` and `secret` add an `envFrom` reference only when their `data` is not empty, as the objects themselves
  render.
- `irsa` is removed; it rendered nothing. For an IRSA role, set
  `serviceAccount.annotations."eks.amazonaws.com/role-arn"` with `serviceAccount.create: true`.

## Maintainers

| Name | Email | Url |
| ---- | ------ | --- |
| Jungyoul Yu | <me@nalbam.com> |  |

## Values

| Key | Type | Default | Description |
|-----|------|---------|-------------|
| additionalConfigmap.enabled | bool | `false` |  |
| additionalConfigmap.names | list | `[]` |  |
| additionalLabels | object | `{}` |  |
| additionalSecret.enabled | bool | `false` |  |
| additionalSecret.names | list | `[]` |  |
| affinity | object | `{}` |  |
| args | list | `[]` |  |
| backoffLimit | int | `0` | Retries of a failed Job. |
| command | list | `[]` |  |
| concurrencyPolicy | string | `"Forbid"` |  |
| configmap.data | object | `{}` | ConfigMap `<fullname>`. Empty data renders no ConfigMap and no `envFrom` reference. |
| configmap.enabled | bool | `false` |  |
| cronWorkflow.configs | list | `[]` |  |
| cronWorkflow.hooks.enabled | bool | `false` |  |
| cronWorkflow.hooks.failed | bool | `false` |  |
| cronWorkflow.hooks.image | string | `"curlimages/curl:latest"` |  |
| cronWorkflow.hooks.nodeSelector | object | `{}` |  |
| cronWorkflow.hooks.payload | string | `"{}"` |  |
| cronWorkflow.hooks.pending | bool | `false` |  |
| cronWorkflow.hooks.running | bool | `false` |  |
| cronWorkflow.hooks.succeeded | bool | `false` |  |
| cronWorkflow.hooks.tolerations | list | `[]` |  |
| cronWorkflow.hooks.url | string | `""` |  |
| cronWorkflow.hooks.verbose | bool | `false` |  |
| cronWorkflow.hostNetwork | bool | `false` |  |
| cronWorkflow.podAnnotations | object | `{}` |  |
| cronWorkflow.podLabels | object | `{}` |  |
| cronWorkflow.suspend | bool | `false` |  |
| cronWorkflow.timezone | string | `""` |  |
| cronWorkflow.ttlSecondsAfterFailure | int | `180` |  |
| cronWorkflow.ttlSecondsAfterSuccess | int | `180` |  |
| cronWorkflow.volumeMounts | list | `[]` |  |
| cronWorkflow.volumes | list | `[]` |  |
| env | list | `[]` |  |
| externalSecrets.data | list | `[]` |  |
| externalSecrets.enabled | bool | `false` |  |
| externalSecrets.refreshInterval | string | `"1h"` |  |
| externalSecrets.secretStoreRef.kind | string | `"ClusterSecretStore"` |  |
| externalSecrets.secretStoreRef.name | string | `"secrets-manager"` |  |
| failedJobsHistoryLimit | int | `3` | Failed Jobs or Workflows to keep. `0` keeps none; null uses the controller default. |
| image.pullPolicy | string | `"IfNotPresent"` |  |
| image.repository | string | `"amazon/aws-cli"` |  |
| image.tag | string | `"latest"` |  |
| imagePullSecrets | list | `[]` |  |
| nodeSelector | object | `{}` |  |
| rbac.create | bool | `false` | ClusterRole and ClusterRoleBinding `<namespace>-<fullname>` for the ServiceAccount. Requires `serviceAccount.create` or `serviceAccount.name`. |
| rbac.rules | list | `[]` |  |
| resources | object | `{}` |  |
| restartPolicy | string | `"Never"` |  |
| schedule | string | `"0 * * * *"` |  |
| startingDeadlineSeconds | int/null | `null` | Maximum seconds after a missed schedule when the controller may still start that Job. Null retains Kubernetes' default. |
| secret.data | object | `{}` | Secret `<fullname>` with base64 values. Empty data renders no Secret and no `envFrom` reference. |
| secret.enabled | bool | `false` |  |
| serviceAccount.annotations | object | `{}` | Annotations of the ServiceAccount, such as `eks.amazonaws.com/role-arn`. |
| serviceAccount.create | bool | `false` |  |
| serviceAccount.name | string | `""` |  |
| successfulJobsHistoryLimit | int | `3` | Successful Jobs or Workflows to keep. `0` keeps none; null uses the controller default. |
| suspend | bool | `false` | Whether to suspend the Kubernetes CronJob; explicit false restores GitOps ownership after a manual pause. |
| tolerations | list | `[]` |  |
| ttlSecondsAfterFinished | int | unset | Seconds to keep a finished Job. `0` deletes it at once. |
| type | string | `"CronJob"` |  |

----------------------------------------------
Autogenerated from chart metadata using [helm-docs v1.14.2](https://github.com/norwoodj/helm-docs/releases/v1.14.2)
