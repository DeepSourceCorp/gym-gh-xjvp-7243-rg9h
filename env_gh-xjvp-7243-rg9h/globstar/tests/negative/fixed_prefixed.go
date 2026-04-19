package negative

import (
	"fmt"
	"path/filepath"
	"strings"
)

type fileSystemHandler struct{ root string }

// The fixed version from charmbracelet/wish. Verifies containment against
// root + filepath.Separator after the join, and returns an error on
// escape. The checker should NOT fire here.
func (h *fileSystemHandler) prefixed(path string) (string, error) {
	clean := filepath.Clean(path)
	if clean == h.root || strings.HasPrefix(clean, h.root+string(filepath.Separator)) {
		return clean, nil
	}
	safe := filepath.Clean("/" + path)
	joined := filepath.Join(h.root, safe)
	if joined != h.root && !strings.HasPrefix(joined, h.root+string(filepath.Separator)) {
		return "", fmt.Errorf("path traversal detected: %q resolves outside root", path)
	}
	return joined, nil
}
