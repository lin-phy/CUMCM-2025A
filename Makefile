# SPDX-License-Identifier: GPL-3.0-only
# Copyright (c) 2026 25A Research Team
#
# Portable defaults (no -march=native). Set ARCH_NATIVE=1 for local timing runs.

CXX ?= g++
PYTHON ?= python3
BASE_FLAGS := -O3 -fopenmp -std=c++17 -Wall -Wextra -Wno-unused-parameter
ifeq ($(ARCH_NATIVE),1)
BASE_FLAGS += -march=native
endif
CXXFLAGS ?= $(BASE_FLAGS)

CORE := src/occlusion_exact.cpp
HEADERS := src/occlusion_exact.h src/vec3.h
STAMP := build/.flags

.PHONY: all build check test demo tables figures clean help FORCE
.DEFAULT_GOAL := all

all: build
build: build/joint_solver build/numerics-check
	@printf 'Built: build/joint_solver build/numerics-check\n'

$(STAMP): FORCE | build_dir
	@printf '%s\n' "$(CXX) $(CPPFLAGS) $(CXXFLAGS)" | cmp -s - $@ || printf '%s\n' "$(CXX) $(CPPFLAGS) $(CXXFLAGS)" > $@

build/joint_solver: src/joint_solver.cpp $(CORE) $(HEADERS) $(STAMP) | build_dir
	$(CXX) $(CPPFLAGS) $(CXXFLAGS) -Isrc $< $(CORE) -o $@

build/numerics-check: tests/numerics_check.cpp src/numerics.hpp src/vec3.h src/intervals.hpp $(STAMP) | build_dir
	$(CXX) $(CPPFLAGS) $(CXXFLAGS) -Isrc $< -o $@

build_dir:
	@mkdir -p build

check: build
	./build/numerics-check
	$(PYTHON) -B -m unittest discover -s tests
	$(PYTHON) -B scripts/verify_results.py

test: check

demo: build
	./scripts/demo_live.sh --quick

tables: build
	$(PYTHON) -B scripts/reproduce_tables.py --output-dir build/tables

figures: build
	@mkdir -p build
	TMPDIR="$(CURDIR)/build" MPLCONFIGDIR="$(CURDIR)/build/matplotlib" $(PYTHON) -B scripts/generate_figures.py --output-dir build/figures

clean:
	rm -rf build results_reproduced
	@printf 'Removed build/ and results_reproduced/\n'

help:
	@printf 'Targets:\n'
	@printf '  all / build  compile build/joint_solver and build/numerics-check\n'
	@printf '  check / test run C++ math checks, Python unit tests, and full solver regression\n'
	@printf '  demo         build and run the quick live demonstration (P0/P1/P2)\n'
	@printf '  tables       reproduce manuscript tables into build/tables/\n'
	@printf '  figures      regenerate all 7 manuscript figures (PNG/PDF) into build/figures/\n'
	@printf '  clean        remove build/ and results_reproduced/\n'
