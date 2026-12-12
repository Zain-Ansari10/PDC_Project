// Parallel-only prime finder: finds all primes up to a limit using OpenMP.
// Uses the same parallelPrimeFinder() as prime_finder.exe and benchmark.exe,
// so its timings are directly comparable. It does not run the sequential
// search, so it does not report speedup; compare its time with
// sequential_prime_finder.exe for the same limit.
//
// Build (from the project root):
//   g++ -O2 -fopenmp src/parallel_prime_finder.cpp src/parallel.cpp src/sequential.cpp -o parallel_prime_finder
// Run:
//   .\parallel_prime_finder.exe

#include <algorithm>
#include <chrono>
#include <iostream>
#include <limits>
#include <vector>

#include <omp.h>

#include "parallel.h"

using namespace std;
using namespace std::chrono;

// Largest accepted upper limit. Keeps the loop counter (i <= limit) from
// overflowing int.
const long long MAX_LIMIT = 2000000000LL;
const int MAX_THREADS = 256;

// Reads one integer from standard input. Returns false on non-numeric input.
static bool readInteger(const char* prompt, long long& value) {
    cout << prompt;
    if (!(cin >> value)) {
        cin.clear();
        cin.ignore(numeric_limits<streamsize>::max(), '\n');
        return false;
    }
    return true;
}

int main() {
    long long limitInput = 0;
    long long threadInput = 0;

    if (!readInteger("Enter upper limit: ", limitInput)) {
        cerr << "Error: upper limit must be an integer.\n";
        return 1;
    }
    if (limitInput < 0 || limitInput > MAX_LIMIT) {
        cerr << "Error: upper limit must be between 0 and " << MAX_LIMIT << ".\n";
        return 1;
    }

    if (!readInteger("Enter number of threads: ", threadInput)) {
        cerr << "Error: number of threads must be an integer.\n";
        return 1;
    }
    if (threadInput < 1 || threadInput > MAX_THREADS) {
        cerr << "Error: number of threads must be between 1 and " << MAX_THREADS << ".\n";
        return 1;
    }

    int limit = static_cast<int>(limitInput);
    int numThreads = static_cast<int>(threadInput);

    // steady_clock is used because high_resolution_clock only has ~1 ms
    // resolution on some MinGW toolchains.
    auto start = steady_clock::now();
    vector<int> primes = parallelPrimeFinder(limit, numThreads);
    auto end = steady_clock::now();

    double executionMs = duration<double, milli>(end - start).count();

    bool ordered = adjacent_find(primes.begin(), primes.end(),
                                 [](int a, int b) { return a >= b; }) == primes.end();

    cout << "\n--- Parallel Prime Finder (OpenMP) ---\n";
    cout << "Upper limit:          " << limit << "\n";
    cout << "Threads requested:    " << numThreads << "\n";
    cout << "Logical processors:   " << omp_get_num_procs() << "\n";
    cout << "Primes found:         " << primes.size() << "\n";
    if (!primes.empty())
        cout << "Largest prime:        " << primes.back() << "\n";
    cout << "Ascending, no dups:   " << (ordered ? "Yes" : "No") << "\n";
    cout << "Execution time:       " << executionMs << " ms\n";

    cout << "\nFirst 100 primes:\n";
    size_t shown = min<size_t>(100, primes.size());
    for (size_t i = 0; i < shown; i++)
        cout << primes[i] << " ";
    cout << "\n";

    return ordered ? 0 : 2;
}
