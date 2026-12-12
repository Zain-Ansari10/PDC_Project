#ifndef SEQUENTIAL_H
#define SEQUENTIAL_H

#include <vector>

// Returns true if n is a prime number.
bool isPrime(int n);

// Finds all primes in [2, limit] using a single thread.
std::vector<int> sequentialPrimeFinder(int limit);

#endif // SEQUENTIAL_H
