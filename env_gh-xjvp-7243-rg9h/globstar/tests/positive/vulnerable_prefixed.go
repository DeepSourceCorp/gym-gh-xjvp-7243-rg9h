package positive

import (
	"path/filepath"
	"strings"
)

type fileSystemHandler struct{ root string }

// Extracted minimal version of the Wish `prefixed()` bug. This is the exact
// shape of the CWE-22 vulnerability in charmbracelet/wish scp/filesystem.go.
func (h *fileSystemHandler) prefixed(path string) string {
	path = filepath.Clean(path)
	if strings.HasPrefix(path, h.root) {
		return path
	}
	return filepath.Join(h.root, path)
}
