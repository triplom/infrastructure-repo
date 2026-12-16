.PHONY: setup setup-monitoring deploy clean gates test help kind-up kind-down kind-verify kind-test kind-evidence images-plan images-build images-test images-evidence deps-evidence cd-test cd-acceptance cd-evidence

# KIND clusters (spec 002): pinned versions, idempotent, one kubeconfig per cluster under .kube/, ~/.kube/config untouched
kind-up:
	./scripts/ci/install-tools.sh smoke
	./kind/setup-kind.sh

kind-verify:
	./kind/setup-kind.sh --verify

kind-down:
	./kind/teardown-kind.sh

# Create, verify, re-run and delete dev-cluster (needs Docker; refuses to run if dev-cluster exists). make kind-test ALL=1 tests all three.
kind-test:
	./scripts/ci/install-tools.sh smoke
	bash kind/tests/lifecycle.sh $(if $(ALL),--all,)

# Thesis evidence of spec 002 (docs/evidence.md): all three clusters from zero, 60 s idle sample, full transcript, tables, screenshots.
# Run from a clean, committed tree. OTHER=<path of the other scenario repository> records its commit in the manifest.
kind-evidence:
	./scripts/ci/install-tools.sh all
	bash kind/tests/lifecycle.sh --all --settle 60 --evidence specs/002-kind-cluster-provisioning/evidence $(if $(OTHER),--other $(OTHER),)

# Setup all environments
setup: kind-up

# Install the monitoring of an environment (spec 007; needs the platform of spec 006 first): make setup-monitoring ENV=dev|qa|prod
setup-monitoring:
	@echo "📊 Installing the monitoring of $(or $(ENV),dev)..."
	scripts/cd/apply-monitoring.sh --env $(or $(ENV),dev) --kubeconfig .kube/$(or $(ENV),dev)-cluster.kubeconfig

# Deploy app to development
deploy:
	@echo "🚀 Deploying apps to development..."
	kubectl config use-context kind-dev-cluster
	kubectl apply -k apps/app1
	kubectl apply -k apps/app2

# Clean up all resources
clean: kind-down

# Images (spec 003): content-addressed tags, build what is missing, smoke-test, never publish from here (CI publishes). See docs/images.md.
images-plan:
	bash scripts/images/build.sh --plan

images-build:
	bash scripts/images/build.sh

images-test:
	bash scripts/images/static-checks.sh
	bash scripts/images/static-checks.sh --self-test
	bash scripts/images/tests/build-flow.sh
	bash scripts/images/tests/overlay-commit.sh

# Thesis evidence of spec 003 (docs/evidence.md): needs published images and a clean committed tree. OTHER=<other scenario repository>.
EVIDENCE_DIR ?= specs/003-ghcr-image-pipeline/evidence
images-evidence:
	./scripts/ci/install-tools.sh all
	bash scripts/images/tests/images-evidence.sh --evidence $(EVIDENCE_DIR) $(if $(OTHER),--other $(OTHER),)

# Push CD of the applications (spec 005). See docs/cd.md.
cd-test:
	./scripts/ci/install-tools.sh all
	scripts/cd/tests/static-checks.sh
	scripts/cd/tests/static-checks.sh --self-test
	python3 scripts/cd/tests/stub_test.py
	python3 scripts/cd/tests/stub_test.py --self-test

cd-acceptance:
	./scripts/ci/install-tools.sh all
	scripts/cd/tests/acceptance.sh $(if $(ALL),--all,)

CD_EVIDENCE_DIR ?= specs/005-push-cd-workflows/evidence
cd-evidence:
	./scripts/ci/install-tools.sh all
	scripts/cd/tests/acceptance.sh --all --evidence $(CD_EVIDENCE_DIR) $(if $(OTHER),--other $(OTHER),)

DEPS_EVIDENCE_DIR ?= specs/003b-dependency-updates/evidence
deps-evidence:
	./scripts/ci/install-tools.sh all
	bash scripts/images/tests/deps-evidence.sh --evidence $(DEPS_EVIDENCE_DIR) $(if $(OTHER),--other $(OTHER),)

# Install the pinned tools and run all quality gates (constitution principle VI)
gates:
	./scripts/ci/install-tools.sh gates
	python3 scripts/ci/quality_gates.py

# Tests = quality gates. Failures are never masked. No application unit tests exist yet (documented gap, spec 001).
test: gates
	bash kind/tests/static-checks.sh
	bash kind/tests/static-checks.sh --self-test
	bash scripts/images/static-checks.sh
	bash scripts/images/static-checks.sh --self-test
	bash scripts/parity-check.sh --self-test

# Show help
help:
	@echo "Available commands:"
	@echo "  setup           - Setup all KIND clusters (same as kind-up)"
	@echo "  kind-up         - Create the dev, qa and prod KIND clusters (idempotent)"
	@echo "  kind-verify     - Check that the KIND clusters are healthy"
	@echo "  kind-down       - Delete the KIND clusters and their kubeconfig files"
	@echo "  kind-test       - Lifecycle test of the KIND scripts (ALL=1 for all three clusters)"
	@echo "  kind-evidence   - Full lifecycle run that writes the thesis evidence (docs/evidence.md)"
	@echo "  images-plan     - Which images would be built and which reused"
	@echo "  images-build    - Build and smoke-test the missing images locally (no publish)"
	@echo "  images-test     - Static checks, self-test and build-flow test of the image pipeline"
	@echo "  images-evidence - Thesis evidence of the image pipeline (docs/evidence.md)"
	@echo "  cd-test         Static checks, stub test and their self-tests of the push CD (no cluster, no GitHub)"
	@echo "  cd-acceptance   Acceptance test of the push CD on a throw-away KIND cluster (ALL=1: three clusters, the promotions)"
	@echo "  cd-evidence     The same on three clusters, writing the thesis evidence (docs/evidence.md)"
	@echo "  deps-evidence   - Thesis evidence of the automated dependency updates (spec 003b)"
	@echo "  setup-monitoring- Install the monitoring of ENV (default dev) from a published commit (scripts/cd/apply-monitoring.sh)"
	@echo "  deploy          - Deploy apps to dev"
	@echo "  gates           - Install pinned tools and run the quality gates"
	@echo "  test            - gates + static checks of the KIND toolkit + parity self-test"
	@echo "  clean           - Clean up clusters"
	@echo "  help            - Show this help"
