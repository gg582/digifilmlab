CXX ?= g++
CXXFLAGS ?= -std=c++17 -O3 -march=native -fopenmp
LDFLAGS ?= -ljpeg

.PHONY: all clean

all: bin/digifilmlab-engine

bin/digifilmlab-engine: src/enlarger_engine.cpp
	mkdir -p bin
	$(CXX) $(CXXFLAGS) $< $(LDFLAGS) -o $@

clean:
	rm -rf bin
