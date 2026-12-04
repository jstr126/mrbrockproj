# Resistor reader benchmark

Value right: exact band code (resistance and tolerance), of all resistors. Auto-binned right: sent to a value bin and correct, of all resistors. Bin precision: of everything sent to a value bin, the share that is right.

| Test set | Board found | Resistors recognised | Value right | Bands right | Power right | Auto-binned right | Bin precision | Non-resistors rejected | Non-resistors in a value bin | Sent to REVIEW | ms mean / p95 / max | Frames >= 100 ms |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| res_test_normal | 99.5% | 95.1% | 84.6% | 95.4% | 89.5% | 82.2% | 98.7% | 90.4% | 0.9% | 12.0% | 48 / 100 / 1066 | 21/400 |
| res_test_heavy | 100.0% | 90.6% | 59.4% | 84.1% | 76.4% | 48.9% | 93.1% | 91.1% | 0.0% | 31.8% | 38 / 77 / 284 | 6/400 |

Most common value mistakes (truth -> read):

- res_test_normal: 36Ω ±5% -> 13Ω ±5% (1); 19.6Ω ±1% -> 866Ω ±1% (1); 348Ω ±1% -> 100Ω ±1% (1); 274kΩ ±2% -> 274kΩ ±1% (1); 820kΩ ±1% -> 680kΩ ±1% (1); 3.16Ω ±0.1% -> 3.16Ω ±1% (1); 3.3Ω ±5% -> 1.3Ω ±5% (1); 9.1Ω ±1% -> 910Ω ±1% (1); 12.7kΩ ±1% -> 13.7kΩ ±1% (1); 845Ω ±1% -> 1.65Ω ±0.25% (1)
- res_test_heavy: 909Ω ±1% -> 180Ω ±1% (1); 191kΩ ±1% -> 390kΩ ±1% (1); 560Ω ±5% -> 56kΩ ±1% (1); 16.9Ω ±1% -> 866kΩ ±1% (1); 2.1Ω ±1% -> 2.2Ω ±1% (1); 240Ω ±1% -> 130Ω ±1% (1); 649Ω ±1% -> 680Ω ±1% (1); 4.32Ω ±1% -> 6.2kΩ ±5% (1); 270Ω ±5% -> 2.2kΩ ±5% (1); 140Ω ±5% -> 5.6MΩ ±1% (1)
