.PHONY: setup setup-monitoring deploy clean gates test help

# Setup all environments
setup:
	@echo "🚀 Setting up all KIND clusters..."
	./kind/setup-kind.sh dev
	./kind/setup-kind.sh qa
	./kind/setup-kind.sh prod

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
clean:
	@echo "🧹 Cleaning up KIND clusters..."
	kind delete cluster --name dev-cluster || true
	kind delete cluster --name qa-cluster || true
	kind delete cluster --name prod-cluster || true

# Install the pinned tools and run all quality gates (constitution principle VI)
gates:
	./scripts/ci/install-tools.sh gates
	python3 scripts/ci/quality_gates.py

# Tests = quality gates. Failures are never masked. No application unit tests exist yet (documented gap, spec 001).
test: gates

# Show help
help:
	@echo "Available commands:"
	@echo "  setup           - Setup all KIND clusters"
	@echo "  setup-monitoring- Setup simple monitoring"
	@echo "  deploy          - Deploy apps to dev"
	@echo "  gates           - Install pinned tools and run the quality gates"
	@echo "  test            - Same as gates (no application unit tests yet)"
	@echo "  clean           - Clean up clusters"
	@echo "  help            - Show this help"
