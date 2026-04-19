package negative

import (
	"os"
	"path/filepath"
)

// Legitimate filepath.Join of constant and config-derived paths. No user
// input. No cleaning of untrusted data. The checker should NOT fire.
func configPath() string {
	home, _ := os.UserHomeDir()
	return filepath.Join(home, ".config", "app", "settings.toml")
}

// Joining two known-safe, program-computed strings.
func logPath(runID string) string {
	return filepath.Join("/var/log/app", runID+".log")
}
