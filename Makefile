.PHONY: setup setup-monitoring deploy clean gates test help kind-up kind-down kind-verify kind-test kind-evidence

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

# Setup simple monitoring
setup-monitoring:
	@echo "📊 Setting up monitoring..."
	./kind/simple-monitoring.sh dev

# Deploy app to development
deploy:
	@echo "🚀 Deploying apps to development..."
	kubectl config use-context kind-dev-cluster
	kubectl apply -k apps/app1
	kubectl apply -k apps/app2

# Clean up all resources
clean: kind-down

# Install the pinned tools and run all quality gates (constitution principle VI)
gates:
	./scripts/ci/install-tools.sh gates
	python3 scripts/ci/quality_gates.py

# Tests = quality gates. Failures are never masked. No application unit tests exist yet (documented gap, spec 001).
test: gates
	bash kind/tests/static-checks.sh
	bash kind/tests/static-checks.sh --self-test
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
	@echo "  setup-monitoring- Setup simple monitoring"
	@echo "  deploy          - Deploy apps to dev"
	@echo "  gates           - Install pinned tools and run the quality gates"
	@echo "  test            - gates + static checks of the KIND toolkit + parity self-test"
	@echo "  clean           - Clean up clusters"
	@echo "  help            - Show this help"
