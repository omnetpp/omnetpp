// Writes ide_format.anf: an analysis file with edge cases (escaping, CDATA
// splitting, empty elements, nested folders), serialized the way the IDE does
// it (see AnalysisSaver.java and XmlUtils.serialize() in the IDE sources).
// test_anf_io.py checks that the Python writer reproduces it byte by byte.
//
// To regenerate: java IdeFormatFixture.java > ide_format.anf

import java.io.StringWriter;
import java.nio.charset.StandardCharsets;
import javax.xml.parsers.DocumentBuilderFactory;
import javax.xml.transform.OutputKeys;
import javax.xml.transform.Transformer;
import javax.xml.transform.TransformerFactory;
import javax.xml.transform.dom.DOMSource;
import javax.xml.transform.stream.StreamResult;
import org.w3c.dom.Document;
import org.w3c.dom.Element;

public class IdeFormatFixture {
    static Document doc;

    static Element add(Element parent, String tag) {
        Element e = doc.createElement(tag);
        parent.appendChild(e);
        return e;
    }

    // same element and attribute creation order as AnalysisSaver.saveAnalysisItem()
    static Element addChart(Element parent, String id, String name, String template, String script,
            String[][] pages, String type, String icon, String resultTypes, String createdWith, String[][] props) {
        Element chart = add(parent, "chart");
        chart.setAttribute("id", id);
        chart.setAttribute("name", name);
        chart.setAttribute("template", template);
        add(chart, "script").appendChild(doc.createCDATASection(script));
        for (String[] page : pages) {
            Element pg = add(chart, "dialogPage");
            pg.setAttribute("id", page[0]);
            pg.setAttribute("label", page[1]);
            pg.appendChild(doc.createCDATASection(page[2]));
        }
        chart.setAttribute("type", type);
        chart.setAttribute("icon", icon);
        chart.setAttribute("resultTypes", resultTypes);
        chart.setAttribute("createdWith", createdWith);
        for (String[] prop : props) {
            Element p = add(chart, "property");
            p.setAttribute("name", prop[0]);
            p.setAttribute("value", prop[1]);
        }
        return chart;
    }

    static Element addFolder(Element parent, String id, String name) {
        Element folder = add(parent, "folder");
        folder.setAttribute("id", id);
        folder.setAttribute("name", name);
        return folder;
    }

    public static void main(String[] args) throws Exception {
        doc = DocumentBuilderFactory.newInstance().newDocumentBuilder().newDocument();
        Element analysis = doc.createElement("analysis");
        analysis.setAttribute("version", "2");
        doc.appendChild(analysis);
        Element inputs = add(analysis, "inputs");
        Element charts = add(analysis, "charts");
        add(inputs, "input").setAttribute("pattern", "results/*.sca");
        add(inputs, "input").setAttribute("pattern", "/project/results/a&b <x> \"y\".vec");

        addChart(charts, "1", "quotes \" ' <angle> & amp, tab\tnewline\nCR\r, éő 𝄞", "barchart_mpl",
                "import math\n# a ]]> in a comment, and a non-BMP character: 𝄞\nprint('é')\n\n",
                new String[][] { { "INPUT", "Input", "<?xml version=\"1.0\"?>\n<xswt>\n  <label text=\"&quot;x&quot;\"/>\n</xswt>\n" },
                                 { "EMPTY", "Empty page", "" } },
                "MATPLOTLIB", "icons/full/obj/barchart.png", "scalar", "OMNeT++ 6.5.0",
                new String[][] { { "filter", "name =~ \"x y\" AND (\n    module =~ **.host[0]\n)" },
                                 { "empty", "" },
                                 { "compare", "a > b && c < d" },
                                 { "matplotlibrc", "lines.linewidth: 2\n" } });

        Element folder = addFolder(charts, "2", "Folder / with slash");
        addChart(folder, "3", "empty script", "linechart_native", "", new String[][] {},
                "LINE", "icons/full/obj/linechart.png", "vector", "", new String[][] {});
        addFolder(folder, "4", "empty folder");

        addChart(charts, "5", "last", "histogramchart_native", "print(1)", new String[][] {},
                "HISTOGRAM", "icons/full/obj/histogramchart.png", "histogram,statistic", "OMNeT++ 6.5.0",
                new String[][] { { "title", "Last" } });

        // as XmlUtils.serialize()
        Transformer transformer = TransformerFactory.newInstance().newTransformer();
        transformer.setOutputProperty(OutputKeys.INDENT, "yes");
        transformer.setOutputProperty("{http://xml.apache.org/xslt}indent-amount", "4");
        StringWriter writer = new StringWriter();
        transformer.transform(new DOMSource(doc), new StreamResult(writer));
        System.out.write(writer.toString().getBytes(StandardCharsets.UTF_8));
        System.out.flush();
    }
}
