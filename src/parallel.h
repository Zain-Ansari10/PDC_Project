#ifndef PARALLEL_H
#define PARALLEL_H

#include <vector>

// Finds all primes in [2, limit] using OpenMP with numThreads threads.
// The returned vector is in ascending order.
std::vector<int> parallelPrimeFinder(int limit, int numThreads);

#endif // PARALLEL_H
