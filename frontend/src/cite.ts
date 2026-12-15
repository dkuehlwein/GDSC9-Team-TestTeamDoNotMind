// Partner theme PT-4.2 (2026-12-14): the plain "Cite as" line that every export carries, so a
// figure can be defended in a report. Same wording as cite_as() in backend/api/routes/report.py
// (the server-side CSV/JSON reports); used by the v1 gaps CSV, the v2 CSV and GeoJSON exports
// and the "How to cite" section on /methods. PT-6.3 (2026-12-14): in the page language; the
// product name stays as it is, so a French citation still finds the English site.
import { lang, type Lang } from "./i18n";

/** "Ocean Protection Gaps, data release <id>, <origin>/methods (accessed <day>). Original
 *  datasets and licences: <origin>/data." */
export function citeAs(
  release: string | null | undefined,
  origin: string,
  date: Date = new Date(),
  l: Lang = lang(),
): string {
  const base = origin.replace(/\/+$/, "");
  const day = date.toISOString().slice(0, 10);
  if (l === "fr")
    return (
      `Ocean Protection Gaps, version des données ${release || "inconnue"}, ${base}/methods (consulté le ${day}). ` +
      `Jeux de données d’origine et licences : ${base}/data.`
    );
  return (
    `Ocean Protection Gaps, data release ${release || "unknown"}, ${base}/methods (accessed ${day}). ` +
    `Original datasets and licences: ${base}/data.`
  );
}
