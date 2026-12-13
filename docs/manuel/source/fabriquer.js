const fs = require("fs");
const d = require("docx");
const contenu = require("./contenu.js");
const { Document, Packer, Paragraph, TextRun, ImageRun, HeadingLevel, AlignmentType, LevelFormat, TableOfContents,
        PageBreak, Footer, PageNumber, BorderStyle, ShadingType } = d;

const POLICE = "Calibri";
const BLEU = "1D4ED8", GRIS = "4B5563", FOND = "EFF6FF";
const LARGEUR = 9026; // A4, marges 2,54 cm, en DXA

const texte = (t, o = {}) => new TextRun({ text: t, font: POLICE, size: 22, ...o });
const para = (t, o = {}) => new Paragraph({ spacing: { after: 120 }, ...o, children: Array.isArray(t) ? t : [texte(t)] });
const etiquette = (nom, t) => para([texte(nom + " ", { bold: true, color: BLEU }), texte(t)]);

function image(nom) {
  const chemin = `/captures/${nom}.png`;
  if (!fs.existsSync(chemin)) return [];
  const largeur = 600, hauteur = Math.round(largeur * 800 / 1280);
  return [new Paragraph({
    alignment: AlignmentType.CENTER, spacing: { before: 120, after: 200 },
    border: { top: { style: BorderStyle.SINGLE, size: 4, color: "D1D5DB" }, bottom: { style: BorderStyle.SINGLE, size: 4, color: "D1D5DB" },
              left: { style: BorderStyle.SINGLE, size: 4, color: "D1D5DB" }, right: { style: BorderStyle.SINGLE, size: 4, color: "D1D5DB" } },
    children: [new ImageRun({ type: "png", data: fs.readFileSync(chemin), transformation: { width: largeur, height: hauteur },
                              altText: { title: nom, description: "Capture d'écran", name: nom } })],
  })];
}

const corps = [];
corps.push(new Paragraph({ spacing: { before: 2400, after: 200 }, alignment: AlignmentType.LEFT, children: [new TextRun({ text: "Assista-Crise", font: POLICE, size: 72, bold: true, color: BLEU })] }));
corps.push(new Paragraph({ spacing: { after: 200 }, children: [new TextRun({ text: "Manuel de formation", font: POLICE, size: 44, bold: true })] }));
corps.push(para([texte("À quoi sert chaque écran, pourquoi il existe, comment s'en servir.", { size: 26, color: GRIS })]));
corps.push(para([texte("Version du 13 décembre 2026 — captures prises sur une commune inventée, pendant un exercice.", { size: 20, color: GRIS })], { spacing: { before: 600 } }));
corps.push(new Paragraph({ children: [new PageBreak()] }));
corps.push(new Paragraph({ heading: HeadingLevel.HEADING_1, children: [new TextRun({ text: "Sommaire", font: POLICE })] }));
corps.push(new TableOfContents("Sommaire", { hyperlink: true, headingStyleRange: "1-2" }));

for (const partie of contenu) {
  corps.push(new Paragraph({ heading: HeadingLevel.HEADING_1, pageBreakBefore: true, children: [new TextRun({ text: partie.partie, font: POLICE })] }));
  if (partie.intro) corps.push(para([texte(partie.intro, { color: GRIS })], { spacing: { after: 240 } }));
  partie.fiches.forEach((f, i) => {
    corps.push(new Paragraph({ heading: HeadingLevel.HEADING_2, pageBreakBefore: i > 0 && !!f.image, children: [new TextRun({ text: f.titre, font: POLICE })] }));
    corps.push(etiquette("À quoi ça sert.", f.sert));
    corps.push(etiquette("Pourquoi.", f.pourquoi));
    corps.push(...image(f.image || ""));
    corps.push(para([texte("Comment faire", { bold: true, color: BLEU })], { keepNext: true }));
    f.comment.forEach(c => corps.push(new Paragraph({ numbering: { reference: "puces", level: 0 }, spacing: { after: 60 }, children: [texte(c)] })));
    if (f.note) corps.push(new Paragraph({
      spacing: { before: 160, after: 160 }, indent: { left: 200, right: 200 },
      shading: { type: ShadingType.CLEAR, fill: FOND, color: "auto" },
      border: { left: { style: BorderStyle.SINGLE, size: 18, color: BLEU, space: 8 } },
      children: [texte("À savoir. ", { bold: true }), texte(f.note)],
    }));
  });
}

const doc = new Document({
  creator: "Assista-Crise", title: "Assista-Crise — Manuel de formation", features: { updateFields: true },
  styles: {
    default: {
      document: { run: { font: POLICE, size: 22 } },
      heading1: { run: { font: POLICE, size: 36, bold: true, color: BLEU }, paragraph: { spacing: { before: 0, after: 200 }, keepNext: true } },
      heading2: { run: { font: POLICE, size: 28, bold: true, color: "111827" }, paragraph: { spacing: { before: 360, after: 140 }, keepNext: true } },
    },
  },
  numbering: { config: [{ reference: "puces", levels: [{ level: 0, format: LevelFormat.BULLET, text: "•", alignment: AlignmentType.LEFT,
    style: { paragraph: { indent: { left: 500, hanging: 260 } } } }] }] },
  sections: [{
    properties: { page: { margin: { top: 1300, bottom: 1300, left: 1440, right: 1440 } } },
    footers: { default: new Footer({ children: [new Paragraph({ alignment: AlignmentType.CENTER, children: [
      new TextRun({ text: "Assista-Crise — Manuel de formation — page ", font: POLICE, size: 16, color: GRIS }),
      new TextRun({ children: [PageNumber.CURRENT], font: POLICE, size: 16, color: GRIS })] })] }) },
    children: corps,
  }],
});
Packer.toBuffer(doc).then(b => { fs.writeFileSync("/sortie/Manuel-Assista-Crise.docx", b); console.log("ecrit", b.length, "octets,", contenu.reduce((n, p) => n + p.fiches.length, 0), "fiches"); });
