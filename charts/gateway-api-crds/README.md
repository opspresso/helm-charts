# Gateway API CRDs Helm Chart

Kubernetes Gateway API CRD를 설치하는 Helm 차트입니다.

## 개요

이 차트는 [kubernetes-sigs/gateway-api](https://github.com/kubernetes-sigs/gateway-api) v1.6.3의 Standard Channel
`standard-install.yaml` 전체를 설치합니다. 원본 파일은 `files/standard-install.yaml`에 수정 없이 두고,
`templates/crds.yaml`이 각 CRD에 `helm.sh/resource-policy: keep`을 추가합니다.

`Chart.yaml`의 `version`은 이 차트의 SemVer이고, `appVersion`은 설치하는 Gateway API 버전입니다.

### 포함된 객체

| 종류 | 이름 | 설명 |
|-----|------|------|
| CRD | `BackendTLSPolicy` | 백엔드 TLS 설정 |
| CRD | `GatewayClass` | Gateway 구현체 정의 |
| CRD | `Gateway` | L4/L7 로드밸런서 설정 |
| CRD | `GRPCRoute` | gRPC 라우팅 규칙 |
| CRD | `HTTPRoute` | HTTP 라우팅 규칙 |
| CRD | `ListenerSet` | Gateway에 붙이는 listener 묶음 |
| CRD | `ReferenceGrant` | 크로스 네임스페이스 참조 권한 |
| CRD | `TCPRoute` | TCP 라우팅 규칙 |
| CRD | `TLSRoute` | TLS 라우팅 규칙 |
| CRD | `UDPRoute` | UDP 라우팅 규칙 |
| ValidatingAdmissionPolicy·Binding | `safe-upgrades.gateway.networking.k8s.io` | experimental channel CRD와 v1.5.0 이전 CRD의 설치를 거부 |

## 삭제와 CRD 보존

CRD를 삭제하면 API server가 그 종류의 모든 객체(Gateway, HTTPRoute 등)를 함께 삭제합니다. 그래서 각 CRD에
`helm.sh/resource-policy: keep`이 있습니다. `helm uninstall`은 CRD를 남기고 admission policy와 binding만 삭제합니다.

CRD를 정말 삭제하려면 클러스터의 Gateway API 객체를 먼저 정리한 뒤 직접 삭제합니다.

```bash
kubectl get crd -o name | grep '\.gateway\.networking\.k8s\.io$' | xargs kubectl delete
```

## 버전 업그레이드

새 버전의 Gateway API가 릴리스되면:

1. [Gateway API Releases](https://github.com/kubernetes-sigs/gateway-api/releases)에서 새 버전(`<VERSION>`, 예: `v1.6.3`)을 확인합니다.
2. 원본 파일을 덮어씁니다. 파일은 수정하지 않습니다.
   ```bash
   VERSION=<VERSION>
   curl -sfL "https://github.com/kubernetes-sigs/gateway-api/releases/download/${VERSION}/standard-install.yaml" \
     -o charts/gateway-api-crds/files/standard-install.yaml
   ```
3. `Chart.yaml`의 `appVersion`을 `<VERSION>`으로, `version`을 다음 차트 버전으로 올리고 이 README의 버전과 표를 갱신합니다.
4. `python3 -m unittest tests/test_gateway_api_crds.py`로 모든 CRD에 keep 정책이 붙는지 확인합니다. 원본 형식이 바뀌어
   CRD에 `metadata.annotations`가 없으면 렌더가 실패합니다.
5. PR을 `main`에 병합합니다. `.github/workflows/push.yml`이 차트를 패키징해 `gh-pages`(`https://opspresso.github.io/helm-charts/`)에 게시합니다.

## 주의사항

- CRD는 클러스터 스코프 리소스입니다.
- 다운그레이드는 권장하지 않습니다. admission policy가 v1.5.0 이전 CRD 설치를 거부합니다.
