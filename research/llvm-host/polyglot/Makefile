# Local incremental reference graph; not a hermetic build.
PYTHON ?= python3
ZIG ?= zig
CXX ?= g++
.PHONY: all
all: polyglot.bin
crust-src/compiler/__init__.py: compiler_src.tar
	mkdir -p crust-src
	tar xf $< -C crust-src
	touch $@
crust.o: checked_add.crust lower.py compile_host.py crust-src/compiler/__init__.py compiler_src.tar
	PYTHONPATH=crust-src $(PYTHON) lower.py checked_add.crust crust.ll
	$(PYTHON) compile_host.py crust.ll $@ O3
zig.o: leaf.zig
	ZIG_GLOBAL_CACHE_DIR=$(CURDIR)/zig-global ZIG_LOCAL_CACHE_DIR=$(CURDIR)/zig-local $(ZIG) build-obj $< -O ReleaseFast -fPIC -fstrip -femit-bin=$@
cpp.o: main.cc
	$(CXX) -std=c++17 -O3 -c $< -o $@
polyglot.bin: crust.o zig.o cpp.o
	$(CXX) $^ -o $@
