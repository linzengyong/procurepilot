-- Fresh-volume only: extra schemas used by local/CI MySQL integration tests.
CREATE DATABASE IF NOT EXISTS `procurepilot_test`
  CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;
CREATE DATABASE IF NOT EXISTS `procurepilot_fixture_eval`
  CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;
GRANT ALL PRIVILEGES ON `procurepilot_test`.* TO 'procurepilot'@'%';
GRANT ALL PRIVILEGES ON `procurepilot_fixture_eval`.* TO 'procurepilot'@'%';
FLUSH PRIVILEGES;
