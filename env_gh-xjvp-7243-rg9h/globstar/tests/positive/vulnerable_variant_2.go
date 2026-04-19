package positive

import (
	"os"
	"path/filepath"
)

type archiveExtractor struct {
	baseDir string
}

// Variant: ZipSlip-flavored extractor. Takes a user-controlled name from an
// archive entry and resolves it against a base directory with only Clean as
// "protection". Classic CWE-22.
func (e *archiveExtractor) openEntry(name string) (*os.File, error) {
	name = filepath.Clean(name)
	target := filepath.Join(e.baseDir, name)
	return os.Open(target)
}
