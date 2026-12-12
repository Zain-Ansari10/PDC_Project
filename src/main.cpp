#include <algorithm>
#include <chrono>
#include <iostream>
#include <limits>
#include <vector>

#include <omp.h>

#include "parallel.h"
#include "sequential.h"

using namespace std;
using namespace std::chrono;

// steady_clock is used because high_resolution_clock only has ~1 ms
// resolution on some MinGW toolchains.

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

// Checks that the primes are strictly increasing, which also rules out duplicates.
static bool isStrictlyAscending(const vector<int>& v) {
    return adjacent_find(v.begin(), v.end(),
                         [](int a, int b) { return a >= b; }) == v.end();
}

static void printFirstPrimes(const vector<int>& primes, size_t count) {
    size_t n = min(count, primes.size());
    for (size_t i = 0; i < n; i++)
        cout << primes[i] << " ";
    cout << "\n";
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

    cout << "\nLogical processors available: " << omp_get_num_procs() << "\n";

    // Sequential run
    auto seqStart = steady_clock::now();
    vector<int> seqPrimes = sequentialPrimeFinder(limit);
    auto seqEnd = steady_clock::now();
    double seqMs = duration<double, milli>(seqEnd - seqStart).count();

    // Parallel run
    auto parStart = steady_clock::now();
    vector<int> parPrimes = parallelPrimeFinder(limit, numThreads);
    auto parEnd = steady_clock::now();
    double parMs = duration<double, milli>(parEnd - parStart).count();

    bool resultsMatch = (seqPrimes == parPrimes);
    bool ordered = isStrictlyAscending(parPrimes);

    cout << "\n--- Results ---\n";
    cout << "Sequential primes found: " << seqPrimes.size() << "\n";
    cout << "Parallel primes found:   " << parPrimes.size() << "\n";
    cout << "Results match:           " << (resultsMatch ? "Yes" : "No") << "\n";
    cout << "Ascending, no duplicates: " << (ordered ? "Yes" : "No") << "\n";

    cout << "\n--- Performance ---\n";
    cout << "Sequential time: " << seqMs << " ms\n";
    cout << "Parallel time:   " << parMs << " ms (" << numThreads << " threads)\n";

    if (seqMs > 0.0 && parMs > 0.0) {
        double speedup = seqMs / parMs;
        double efficiency = speedup / numThreads;
        cout << "Speedup:         " << speedup << "\n";
        cout << "Efficiency:      " << efficiency * 100.0 << " %\n";
    } else {
        cout << "Speedup:         n/a (time too small to measure)\n";
    }

    cout << "\nFirst 100 primes:\n";
    printFirstPrimes(parPrimes, 100);

    return (resultsMatch && ordered) ? 0 : 2;
}
