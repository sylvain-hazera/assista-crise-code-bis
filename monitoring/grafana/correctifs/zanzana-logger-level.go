package logger

import "go.uber.org/zap/zapcore"

// Level : méthode exigée par l'interface Logger d'openfga >= 1.2x (ajouté le 20/12/2026 pour
// compiler Grafana 13.3.3 avec openfga 1.23.0, version corrigée de CVE-2026-137181). Debug =
// tout est actif : les appelants ne sautent aucun travail, comportement d'avant.
func (l *ZanzanaLogger) Level() zapcore.Level { return zapcore.DebugLevel }
