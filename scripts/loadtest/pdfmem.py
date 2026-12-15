"""Peak memory of a PDF report by table rows (5D-L). Each size in a fresh process."""
import resource, subprocess, sys
from datetime import datetime

if len(sys.argv) > 1:
    n = int(sys.argv[1])
    from app.core.reports import Report, Table, render_report_html
    from app.core.run_report import render_pdf
    rows = [[f"LA-Q{i}", "Approve invoice and send the refund email", "", "Passed", f"LA-{i}",
             "Open the billing page and check the total amount", "Passed", "LA-I12, LA-I40", "Linked"] for i in range(n)]
    rep = Report(title="LA Alpha", scope="Requirement traceability", filename="x",
                 tables=[Table("Traceability", ["Requirement", "Name", "External ID", "Status", "Case", "Title",
                                                "Latest", "Issues", "Link"], rows)])
    base = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    pdf = render_pdf(render_report_html(rep, "Org", "Ada", datetime.now()))
    print(f"{n} rows: peak {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024} MB (start {base // 1024} MB), {len(pdf) // 1024} KB")
else:
    for n in (250, 500, 1000, 2000):
        subprocess.run([sys.executable, __file__, str(n)])
