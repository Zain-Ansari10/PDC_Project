# Test Cases

Build from the project root:

```bash
g++ -O2 -fopenmp src/main.cpp src/sequential.cpp src/parallel.cpp -o prime_finder
```

For every valid case, the program output must show:

- `Results match: Yes` (sequential and parallel vectors are identical)
- `Ascending, no duplicates: Yes`
- Prime counts equal to the expected value

## 1. Correctness (known prime counts)

| # | Upper limit | Threads | Expected primes | Notes                    |
|---|-------------|---------|-----------------|--------------------------|
| 1 | 100         | 4       | 25              | First prime is 2         |
| 2 | 1,000       | 4       | 168             |                          |
| 3 | 10,000      | 3       | 1,229           | Odd thread count         |
| 4 | 100,000     | 8       | 9,592           |                          |
| 5 | 1,000,000   | 4       | 78,498          | Main benchmark size      |

## 2. Small limits and edge cases

| # | Upper limit | Threads | Expected primes | Notes                                  |
|---|-------------|---------|-----------------|----------------------------------------|
| 6 | 0           | 4       | 0               | Empty range                            |
| 7 | 1           | 2       | 0               | 1 is not prime                         |
| 8 | 2           | 4       | 1               | More threads than numbers to check     |
| 9 | 10          | 16      | 4               | 2, 3, 5, 7; more threads than numbers  |
| 10| 1,000       | 1       | 168             | Single-thread parallel run             |

## 3. Invalid input (program must print an error and exit with code 1)

| #  | Upper limit | Threads | Expected result                         |
|----|-------------|---------|-----------------------------------------|
| 11 | -5          | 4       | Error: upper limit out of range         |
| 12 | 100         | 0       | Error: number of threads out of range   |
| 13 | 100         | -2      | Error: number of threads out of range   |
| 14 | abc         | –       | Error: upper limit must be an integer   |
| 15 | 100         | xyz     | Error: number of threads must be an integer |

## Results log

| # | Date | Pass/Fail | Notes |
|---|------|-----------|-------|
|   |      |           |       |
