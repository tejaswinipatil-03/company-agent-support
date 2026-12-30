"""Generate 5 realistic multi-page text-based PDFs for Stage 2 evaluation."""

from pathlib import Path

DOCS = {
    "employee_handbook.pdf": [
        (
            "Northstar Corp Employee Handbook - Page 1: Annual Leave (HR-101)\n\n"
            "Policy Code HR-101 governs standard annual paid leave. Full-time employees receive "
            "20 days of annual paid leave per calendar year, accrued monthly. Part-time employees "
            "working at least 20 hours per week receive 10 days of annual paid leave per year.\n\n"
            "Unused annual leave up to a maximum of 5 days may be carried over into the next "
            "calendar year, provided it is used by March 31. Any carried-over balance not used "
            "by March 31 expires automatically. Employees must submit annual leave requests at "
            "least 5 business days in advance for trips exceeding 3 consecutive days."
        ),
        (
            "Northstar Corp Employee Handbook - Page 2: Sick & Bereavement Leave (HR-102, HR-103)\n\n"
            "Policy Code HR-102 provides 10 paid sick days per calendar year for personal illness "
            "or medical appointments. Sick days do not carry over to the following year. If an "
            "employee is absent for more than 3 consecutive workdays, a medical certificate from "
            "a licensed physician is required upon return.\n\n"
            "Policy Code HR-103 grants 5 days of paid bereavement leave in the event of the death "
            "of an immediate family member (spouse, parent, child, or sibling)."
        ),
        (
            "Northstar Corp Employee Handbook - Page 3: Parental & Sabbatical Leave (HR-104, HR-105)\n\n"
            "Policy Code HR-104 provides 16 weeks of fully paid parental leave for primary and "
            "secondary caregivers following birth, adoption, or foster placement. Employees may "
            "request up to 4 additional weeks of unpaid parental leave with manager approval.\n\n"
            "Policy Code HR-105 offers a 4-week paid sabbatical after 5 continuous years of "
            "full-time service. Sabbatical scheduling requires 60 days advance notice."
        ),
        (
            "Northstar Corp Employee Handbook - Page 4: Working Hours & Remote Stipend (HR-201, HR-202)\n\n"
            "Policy Code HR-201 establishes standard working hours of 40 hours per week, with "
            "mandatory core collaboration hours from 10:00 to 16:00 local time. Hybrid employees "
            "are expected to work from an assigned office 3 days per week.\n\n"
            "Policy Code HR-202 provides an annual remote home-office stipend of $400 per "
            "calendar year for ergonomic chairs, monitors, or keyboards."
        ),
        (
            "Northstar Corp Employee Handbook - Page 5: Public Holidays & Overtime (HR-203)\n\n"
            "Policy Code HR-203 lists 11 paid company holidays each year. Non-exempt employees "
            "who work authorized overtime receive 1.5x their regular hourly rate.\n\n"
            "Exempt employees required to work on a scheduled company holiday may take a "
            "compensatory day off (comp-off) within 30 calendar days of the holiday worked."
        ),
        (
            "Northstar Corp Employee Handbook - Page 6: Dress Code & Conduct (HR-301, HR-302)\n\n"
            "Policy Code HR-301 sets the office dress code as business casual Monday through "
            "Thursday, and smart casual on Fridays. Safety footwear is mandatory in warehouse areas.\n\n"
            "Policy Code HR-302 requires all employees to disclose any external board roles or "
            "potential conflicts of interest to Legal within 14 calendar days."
        ),
    ],
    "it_security_policy.pdf": [
        (
            "IT Security Policy - Page 1: Passwords & MFA (SEC-101)\n\n"
            "Policy Code SEC-101 requires all corporate passwords to be at least 14 characters "
            "long and include uppercase, lowercase, numbers, and symbols. Passwords must be "
            "rotated every 180 days.\n\n"
            "Multi-factor authentication (MFA) is mandatory for all SSO logins. Engineers with "
            "production environment access must use a FIDO2 hardware security key."
        ),
        (
            "IT Security Policy - Page 2: Laptop Lifecycle & Loss Reporting (SEC-102)\n\n"
            "Policy Code SEC-102 states that company-issued laptops are replaced every 36 months "
            "(3 years) by IT Support. Full-disk encryption must remain enabled at all times.\n\n"
            "If a company laptop or mobile device is lost or stolen, the employee must report "
            "it to SEC-DESK within 2 hours so remote wipe can be triggered immediately."
        ),
        (
            "IT Security Policy - Page 3: VPN & Public Wi-Fi (SEC-201)\n\n"
            "Policy Code SEC-201 mandates using the corporate WireGuard VPN whenever connecting "
            "from public Wi-Fi, hotels, or airports. Split-tunneling is disabled by default.\n\n"
            "Active VPN sessions automatically time out and require re-authentication after "
            "12 hours."
        ),
        (
            "IT Security Policy - Page 4: Phishing & Support SLAs (SEC-202)\n\n"
            "Policy Code SEC-202 instructs employees to forward any suspicious or phishing emails "
            "as an attachment to phish@northstar.example without clicking links.\n\n"
            "IT Support targets a 24-hour response SLA for urgent security or lockout tickets, "
            "and a 72-hour SLA for standard software or hardware requests."
        ),
        (
            "IT Security Policy - Page 5: USB & SaaS Controls (SEC-301, SEC-302)\n\n"
            "Policy Code SEC-301 blocks removable USB storage devices on all corporate workstations "
            "by default. Temporary exceptions require CISO approval.\n\n"
            "Policy Code SEC-302 prohibits connecting unapproved third-party SaaS apps or AI tools "
            "to corporate Google Workspace accounts without an InfoSec vendor review."
        ),
        (
            "IT Security Policy - Page 6: Data Classification & Retention (SEC-303)\n\n"
            "Policy Code SEC-303 classifies company data into Public, Internal, and Confidential. "
            "Customer PII and payroll files are strictly Confidential.\n\n"
            "Internal chat logs are retained for 90 days, while audited financial records must be "
            "retained for 7 years."
        ),
    ],
    "travel_expense_policy.pdf": [
        (
            "Travel & Expense Policy - Page 1: Pre-Approval & Flights (TRV-101)\n\n"
            "Policy Code TRV-101 requires flights to be booked at least 14 days before departure "
            "through the corporate travel portal. Domestic and short-haul flights under 6 hours "
            "must be booked in economy class.\n\n"
            "For international flights of 6 hours or longer, employees may book premium economy."
        ),
        (
            "Travel & Expense Policy - Page 2: Domestic Meal & Lodging Caps (TRV-204)\n\n"
            "Policy Code TRV-204 applies to domestic business travel. The daily domestic meal "
            "allowance is capped at $65 per day, and domestic hotel lodging is capped at $220 "
            "per night before taxes.\n\n"
            "Alcoholic beverages are excluded from standard meal reimbursements under TRV-204."
        ),
        (
            "Travel & Expense Policy - Page 3: International Meal & Lodging Caps (TRV-205)\n\n"
            "Policy Code TRV-205 applies to international business travel outside the employee's "
            "home country. The daily international meal allowance is capped at $95 per day, and "
            "international hotel lodging is capped at $340 per night before taxes.\n\n"
            "Foreign currency charges are converted using the corporate card settlement rate."
        ),
        (
            "Travel & Expense Policy - Page 4: Ground Transport & Mileage (TRV-206)\n\n"
            "Policy Code TRV-206 reimburses personal vehicle business mileage at $0.67 per mile. "
            "Rideshare and taxi trips within a city are capped at $50 per trip.\n\n"
            "Airport transfers may exceed the $50 cap when public transit is unavailable."
        ),
        (
            "Travel & Expense Policy - Page 5: Receipts & Finance SLA (TRV-301)\n\n"
            "Policy Code TRV-301 requires itemized receipts for any single expense over $25. "
            "Expense reports must be submitted within 15 calendar days after the trip ends.\n\n"
            "Once approved by a manager, Finance targets a 72-hour reimbursement SLA via direct "
            "deposit."
        ),
        (
            "Travel & Expense Policy - Page 6: Client Entertainment & Gifts (TRV-302)\n\n"
            "Policy Code TRV-302 caps client entertainment dinners at $120 per person, including "
            "tax and tip, and requires listing all attendees on the receipt.\n\n"
            "Vendor gifts valued over $50 must be politely declined or surrendered to Compliance."
        ),
    ],
    "approver_guidelines.pdf": [
        (
            "Approver Guidelines - Page 1: Approval SLAs & Delegation (APR-101)\n\n"
            "Policy Code APR-101 requires approvers to review all leave and expense requests "
            "within 48 hours of submission.\n\n"
            "If an approver will be out of office for more than 2 business days, they must assign "
            "a backup delegate in the portal before leaving."
        ),
        (
            "Approver Guidelines - Page 2: Leave Conflict & Balance Checks (APR-102)\n\n"
            "Policy Code APR-102 states that nobody may approve their own leave or expense "
            "request. Approvers must verify sufficient leave balance and ensure no more than "
            "2 team members in the same function are on leave simultaneously."
        ),
        (
            "Approver Guidelines - Page 3: Expense Audit & Exceptions (APR-201, APR-202)\n\n"
            "Policy Code APR-201 requires VP co-signature for any single expense report totaling "
            "more than $1,500.\n\n"
            "Policy Code APR-202 requires a written justification memo for expense reports "
            "submitted more than 15 days after trip completion."
        ),
        (
            "Approver Guidelines - Page 4: Escalation Matrix (APR-301, APR-999)\n\n"
            "Policy Code APR-301 requires approvers to escalate repeated policy violations to HR "
            "within 24 hours.\n\n"
            "Suspected expense fraud or falsified receipts must be tagged with code APR-999 and "
            "routed directly to Internal Audit without alerting the submitter."
        ),
        (
            "Approver Guidelines - Page 5: Contractors & Interns (APR-302)\n\n"
            "Policy Code APR-302 clarifies that external contractors are ineligible for paid "
            "annual leave under HR-101 and receive 0 carryover days.\n\n"
            "Any business travel requested for interns requires written director sign-off prior "
            "to booking."
        ),
        (
            "Approver Guidelines - Page 6: Quarterly Audit Trail (APR-401)\n\n"
            "Policy Code APR-401 requires department approvers to export quarterly approval logs "
            "on the 5th business day of each quarter and retain audit notes for 3 years."
        ),
    ],
    "admin_ops_manual.pdf": [
        (
            "Admin Operations Manual - Page 1: Backups & Recovery (ADM-101)\n\n"
            "Policy Code ADM-101 defines database backup schedules. Incremental MySQL backups "
            "run every 6 hours, and a full encrypted snapshot runs daily at 02:00 UTC.\n\n"
            "The Recovery Point Objective (RPO) is 6 hours and the Recovery Time Objective (RTO) "
            "is 4 hours."
        ),
        (
            "Admin Operations Manual - Page 2: Document & Role Audits (ADM-204)\n\n"
            "Policy Code ADM-204 requires system admins to audit ChromaDB document role "
            "permissions on the first Monday of every month.\n\n"
            "Updated policy PDFs must be re-indexed within 24 hours of HR publication."
        ),
        (
            "Admin Operations Manual - Page 3: Incident Severity & Paging (ADM-301)\n\n"
            "Policy Code ADM-301 defines incident response targets: Sev-1 outages require "
            "on-call acknowledgment within 15 minutes, and Sev-2 incidents within 1 hour.\n\n"
            "A blameless post-mortem document must be published within 5 business days of Sev-1 "
            "resolution."
        ),
        (
            "Admin Operations Manual - Page 4: User Onboarding & Offboarding (ADM-401)\n\n"
            "Policy Code ADM-401 requires admins to disable user accounts and revoke active JWT "
            "sessions within 1 hour of receiving an HR offboarding notice.\n\n"
            "Shared internal service tokens must be rotated every 90 days."
        ),
        (
            "Admin Operations Manual - Page 5: API Quotas & Rate Limits (ADM-501)\n\n"
            "Policy Code ADM-501 configures automated usage alerts when daily Gemini API calls "
            "reach 80% of the configured quota.\n\n"
            "During external LLM outages, admins must enable maintenance mode on the chat endpoint."
        ),
        (
            "Admin Operations Manual - Page 6: Log Retention (ADM-601)\n\n"
            "Policy Code ADM-601 requires rotating application logs weekly and archiving system "
            "error logs in cold storage for 180 days."
        ),
    ],
}


def _wrap_lines(text: str, width: int = 88) -> list[str]:
    lines: list[str] = []
    for paragraph in text.split("\n"):
        if not paragraph.strip():
            lines.append("")
            continue
        words = paragraph.split(" ")
        current = ""
        for w in words:
            candidate = f"{current} {w}".strip()
            if len(candidate) <= width:
                current = candidate
            else:
                lines.append(current)
                current = w
        if current:
            lines.append(current)
    return lines


def build_pdf(pages: list[str]) -> bytes:
    """Build a valid multi-page text PDF in pure Python."""
    objects: list[bytes] = []
    kids_refs: list[str] = []
    page_objs: list[bytes] = []
    font_obj_num = 3 + len(pages) * 2

    for idx, page_text in enumerate(pages):
        page_num = 3 + idx * 2
        content_num = page_num + 1
        kids_refs.append(f"{page_num} 0 R")

        wrapped = _wrap_lines(page_text)
        stream_lines = ["BT", "/F1 11 Tf", "50 750 Td", "15 TL"]
        for i, line in enumerate(wrapped):
            safe = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            if i == 0:
                stream_lines.append(f"({safe}) Tj")
            else:
                stream_lines.append(f"T* ({safe}) Tj")
        stream_lines.append("ET")
        stream = "\n".join(stream_lines).encode("latin-1")

        page_objs.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Contents {content_num} 0 R /Resources << /Font << /F1 {font_obj_num} 0 R >> >> >>".encode(
                "latin-1"
            )
        )
        page_objs.append(
            f"<< /Length {len(stream)} >>\nstream\n".encode("latin-1") + stream + b"\nendstream"
        )

    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objects.append(
        f"<< /Type /Pages /Kids [{' '.join(kids_refs)}] /Count {len(pages)} >>".encode("latin-1")
    )
    objects.extend(page_objs)
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")

    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for i, obj in enumerate(objects, start=1):
        offsets.append(len(pdf))
        pdf.extend(f"{i} 0 obj\n".encode("latin-1") + obj + b"\nendobj\n")

    xref_pos = len(pdf)
    pdf.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode("latin-1"))
    for off in offsets[1:]:
        pdf.extend(f"{off:010d} 00000 n \n".encode("latin-1"))

    pdf.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode(
            "latin-1"
        )
    )
    return bytes(pdf)


def main() -> None:
    out_dir = Path(__file__).resolve().parent / "docs"
    out_dir.mkdir(parents=True, exist_ok=True)
    for filename, pages in DOCS.items():
        (out_dir / filename).write_bytes(build_pdf(pages))
        print(f"Generated {out_dir / filename} ({len(pages)} pages)")


if __name__ == "__main__":
    main()
