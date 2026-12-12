// Automated benchmark: runs the sequential and parallel prime finders for
// several input sizes and thread counts, and writes every run to a CSV file.
//
// Build (from the project root):
//   g++ -O2 -fopenmp src/benchmark.cpp src/sequential.cpp src/parallel.cpp -o benchmark
// Run:
//   .\benchmark.exe                      (writes results/benchmark_results.csv)
//   .\benchmark.exe path\to\output.csv

#include <chrono>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <string>
#include <vector>

#include <omp.h>

#include "parallel.h"
#include "sequential.h"

using namespace std;
using namespace std::chrono;

const vector<int> INPUT_LIMITS = {100000, 500000, 1000000};
const vector<int> THREAD_COUNTS = {1, 2, 4, 8, 12, 16};
const int RUNS_PER_CONFIG = 5;

// Runs fn() and returns how long it took, in milliseconds.
// steady_clock is used because high_resolution_clock only has ~1 ms
// resolution on some MinGW toolchains.
template <typename Fn>
static double timeMs(Fn fn) {
    auto start = steady_clock::now();
    fn();
    auto end = steady_clock::now();
    return duration<double, milli>(end - start).count();
}

int main(int argc, char* argv[]) {
    string outputPath = (argc > 1) ? argv[1] : "results/benchmark_results.csv";

    ofstream csv(outputPath);
    if (!csv) {
        cerr << "Error: cannot open " << outputPath << " for writing.\n"
             << "Run this program from the project root, or pass an output path.\n";
        return 1;
    }

    int processors = omp_get_num_procs();
    cout << "Logical processors available: " << processors << "\n";
    cout << "Runs per configuration: " << RUNS_PER_CONFIG << "\n\n";

    csv << "input_limit,threads,run,sequential_ms,parallel_ms,speedup,efficiency\n";
    csv << fixed << setprecision(4);

    // Warm-up: the first parallel region pays a one-off cost to create the
    // OpenMP thread pool. Doing it here keeps that cost out of the first
    // measured run.
    parallelPrimeFinder(1000, processors);

    bool allMatch = true;

    for (int limit : INPUT_LIMITS) {
        for (int threads : THREAD_COUNTS) {
            if (threads > processors) {
                cout << "Skipping " << threads << " threads (only "
                     << processors << " logical processors)\n";
                continue;
            }

            double seqTotal = 0.0;
            double parTotal = 0.0;

            for (int run = 1; run <= RUNS_PER_CONFIG; run++) {
                vector<int> seqPrimes;
                vector<int> parPrimes;

                double seqMs = timeMs([&] { seqPrimes = sequentialPrimeFinder(limit); });
                double parMs = timeMs([&] { parPrimes = parallelPrimeFinder(limit, threads); });

                if (seqPrimes != parPrimes) {
                    cerr << "Mismatch: limit=" << limit << " threads=" << threads
                         << " run=" << run << "\n";
                    allMatch = false;
                }

                double speedup = (parMs > 0.0) ? seqMs / parMs : 0.0;
                double efficiency = speedup / threads;

                csv << limit << ',' << threads << ',' << run << ','
                    << seqMs << ',' << parMs << ','
                    << speedup << ',' << efficiency << '\n';

                seqTotal += seqMs;
                parTotal += parMs;
            }

            double seqAvg = seqTotal / RUNS_PER_CONFIG;
            double parAvg = parTotal / RUNS_PER_CONFIG;
            cout << "limit=" << setw(8) << limit
                 << "  threads=" << setw(2) << threads
                 << "  seq=" << fixed << setprecision(2) << setw(8) << seqAvg << " ms"
                 << "  par=" << setw(8) << parAvg << " ms"
                 << "  speedup=" << setprecision(2) << seqAvg / parAvg << "\n";
        }
    }

    cout << "\nResults written to " << outputPath << "\n";
    if (!allMatch) {
        cerr << "Warning: some parallel results did not match the sequential results.\n";
        return 2;
    }
    cout << "All parallel results matched the sequential results.\n";
    return 0;
}
