# Pilot statistics

- **n_reviews**: 220478
- **n_games_with_reviews**: 96
- **n_users**: 213591
- **reviews_per_game_median**: 3010.0
- **positive_rate**: 0.886
- **share_received_for_free**: 0.019
- **share_refunded**: 0.005

## Reviews by period

- history: 154864
- valid: 33014
- test: 32600

## Users by number of reviews in the pilot pool

- >=1: 213591
- >=2: 5955
- >=3: 646
- >=5: 47
- >=10: 5

## Thresholds

| min reviews | users | eligible valid users | eligible test users |
|---|---|---|---|
| 3 | 646 | 102 | 87 |
| 5 | 47 | 14 | 11 |

## Crawl

- **backend**: new
- **elapsed_min_this_run**: 38.1
- **requests**: 3693
- **ok**: 3693
- **throttled**: 0
- **errors**: 0
- **sec_per_game**: 22.8
- **projected_hours_full**: 12.0
- **note**: eligible users in the full pool will be much higher than the pilot (overlap grows super-linearly with the number of games)
