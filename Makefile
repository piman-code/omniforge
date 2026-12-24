# 회귀 시험 전체. 자세한 설명은 docs/DEVELOPMENT.md 「시험」.
.PHONY: check
check:
	python3 -B scripts/test_product.py
