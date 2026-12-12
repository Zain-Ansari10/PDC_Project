// Sequential-only prime finder: finds all primes up to a limit using a
// single thread. Uses the same sequentialPrimeFinder() as prime_finder.exe
// and benchmark.exe, so its timings are directly comparable.
//
// Build (from the project root):
//   g++ -O2 src/sequential_prime_finder.cpp src/sequential.cpp -o sequential_prime_finder
// Run:
//   .\sequential_prime_finder.exe

#include <algorithm>
#include <chrono>
#include <iostream>
#include <limits>
#include <vector>

#include "sequential.h"

using namespace std;
using namespace std::chrono;

// Largest accepted upper limit. Keeps the loop counter (i <= limit) from
// overflowing int.
const long long MAX_LIMIT = 2000000000LL;

int main() {
    long long limitInput = 0;

    cout << "Enter upper limit: ";
    if (!(cin >> limitInput)) {
        cerr << "Error: upper limit must be an integer.\n";
        return 1;
    }
    if (limitInput < 0 || limitInput > MAX_LIMIT) {
        cerr << "Error: upper limit must be between 0 and " << MAX_LIMIT << ".\n";
        return 1;
    }

    int limit = static_cast<int>(limitInput);

    // steady_clock is used because high_resolution_clock only has ~1 ms
    // resolution on some MinGW toolchains.
    auto start = steady_clock::now();
    vector<int> primes = sequentialPrimeFinder(limit);
    auto end = steady_clock::now();

    double executionMs = duration<double, milli>(end - start).count();

    cout << "\n--- Sequential Prime Finder (1 thread) ---\n";
    cout << "Upper limit:    " << limit << "\n";
    cout << "Primes found:   " << primes.size() << "\n";
    if (!primes.empty())
        cout << "Largest prime:  " << primes.back() << "\n";
    cout << "Execution time: " << executionMs << " ms\n";

    cout << "\nFirst 100 primes:\n";
    size_t shown = min<size_t>(100, primes.size());
    for (size_t i = 0; i < shown; i++)
        cout << primes[i] << " ";
    cout << "\n";

    return 0;
}
