CXX ?= g++
OPT_ARCH ?=
CXXFLAGS ?= -std=c++17 -O3 $(OPT_ARCH) -fopenmp
LDFLAGS ?= -ljpeg
EXE_EXT ?=

.PHONY: all clean

all: bin/digifilmlab-engine$(EXE_EXT)

bin/digifilmlab-engine$(EXE_EXT): src/enlarger_engine.cpp
	mkdir -p bin
	$(CXX) $(CXXFLAGS) $< $(LDFLAGS) -o $@

clean:
	rm -rf bin
