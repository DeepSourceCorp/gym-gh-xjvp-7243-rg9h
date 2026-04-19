package negative

import (
	"errors"
	"path/filepath"
	"strings"
)

// Alternative safe pattern using filepath.Rel as the containment check.
// The checker should NOT fire here.
func safeJoinWithRel(root, userPath string) (string, error) {
	joined := filepath.Join(root, filepath.Clean("/"+userPath))
	rel, err := filepath.Rel(root, joined)
	if err != nil || strings.HasPrefix(rel, "..") {
		return "", errors.New("path outside root")
	}
	return joined, nil
}
