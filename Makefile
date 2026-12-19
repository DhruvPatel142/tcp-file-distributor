PARTS = Part1 Part2_Case1 Part2_Case2 Part2_Case2_Enhanced
.PHONY: all clean check benchmark $(PARTS)
all: $(PARTS)
$(PARTS):
	$(MAKE) -C $@
clean:
	@for part in $(PARTS); do $(MAKE) -C $$part clean || exit 1; done
check: all
	python3 tests/test_part1.py
	python3 tests/run_part2_failure_tests.py
	python3 tests/test_case2_empty_file_resume.py
	python3 tests/benchmark.py --check
benchmark: all
	python3 tests/benchmark.py
