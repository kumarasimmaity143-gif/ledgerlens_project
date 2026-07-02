"""
LedgerLens Streamlit UI.
Two tabs: Upload (submit a receipt/invoice) and Review Queue (fix flagged fields).
"""
import json
import os
import requests
import streamlit as st

API_URL = os.getenv("LEDGERLENS_API_URL", "http://localhost:8000")

st.set_page_config(page_title="LedgerLens", page_icon="🧾", layout="wide")
st.title("🧾 LedgerLens — Document Intelligence")

tab_upload, tab_review = st.tabs(["📤 Upload", "🔍 Review Queue"])

# ---------------- Upload tab ----------------
with tab_upload:
    st.subheader("Upload a receipt or invoice")
    uploaded = st.file_uploader("Choose an image or PDF", type=["jpg", "jpeg", "png", "pdf"])

    if uploaded and st.button("Extract data"):
        with st.spinner("Running moderation + extraction..."):
            files = {"file": (uploaded.name, uploaded.getvalue(), uploaded.type)}
            try:
                resp = requests.post(f"{API_URL}/ingest", files=files, timeout=60)
            except requests.exceptions.ConnectionError:
                st.error(f"Could not reach API at {API_URL}. Is the FastAPI server running?")
                st.stop()

        if resp.status_code != 200:
            st.error(f"Error: {resp.text}")
        else:
            data = resp.json()
            col1, col2 = st.columns([1, 1])
            with col1:
                if (uploaded.type or "").startswith("image/"):
                    st.image(uploaded, caption="Uploaded document", use_column_width=True)
                else:
                    st.info(f"📄 {uploaded.name} (PDF preview not shown)")
            with col2:
                status = data["status"]
                if status == "blocked":
                    st.error(f"🚫 Blocked: {data['blocked_reason']}")
                elif status == "auto_approved":
                    st.success("✅ Auto-approved — all fields above confidence threshold")
                else:
                    st.warning(f"⚠️ Pending review — flagged fields: {', '.join(data['flagged_fields'])}")

                if data.get("extracted"):
                    st.json(data["extracted"])
                st.caption(f"doc_id: {data['doc_id']}  |  cost: ${data.get('cost_usd', 0):.5f}")

# ---------------- Review tab ----------------
with tab_review:
    st.subheader("Review queue")
    st.caption("Pending items need approval; approved items stay here until you delete them.")
    if st.button("🔄 Refresh queue"):
        st.rerun()

    try:
        resp = requests.get(f"{API_URL}/review", timeout=30)
        rows = resp.json() if resp.status_code == 200 else []
    except requests.exceptions.ConnectionError:
        st.error(f"Could not reach API at {API_URL}. Is the FastAPI server running?")
        rows = []

    if not rows:
        st.info("No documents yet. Upload one in the Upload tab. 🎉")

    for row in rows:
        status = row.get("status", "pending_review")
        badge = "✅ Approved" if status == "approved" else "⏳ Pending review"
        approved_key = f"approved_{row['doc_id']}"

        with st.expander(f"📄 {row['filename']} — {badge}  ({row['doc_id'][:8]}...)"):
            if row.get("flagged_fields"):
                st.write(f"**Flagged fields:** {', '.join(row['flagged_fields'])}")

            # For approved docs this is the corrected (reviewed) data; for pending it's
            # the raw extraction. Either way it's what gets edited and downloaded.
            data = json.loads(row["extracted_json"])

            # Line items are a flat list of records, so a table view works well here.
            if isinstance(data, dict) and data.get("line_items"):
                st.caption("Line items")
                st.dataframe(data["line_items"], use_container_width=True)

            # The full invoice is a nested structure (each field is {value, confidence}
            # plus a line_items list), which a table editor can't represent. Edit it as
            # JSON so it round-trips cleanly back into the InvoiceSchema contract.
            st.caption("Correct the extracted data (must stay valid JSON matching the schema):")
            edited_text = st.text_area(
                "Extracted data (JSON)",
                value=json.dumps(data, indent=2),
                height=400,
                key=f"editor_{row['doc_id']}",
            )

            col_approve, col_delete = st.columns([3, 1])

            with col_approve:
                if st.button("✅ Approve corrected data", key=f"approve_{row['doc_id']}"):
                    try:
                        json.loads(edited_text)  # fail fast on malformed JSON before the API call
                    except json.JSONDecodeError as e:
                        st.error(f"Invalid JSON — fix and try again: {e}")
                    else:
                        payload = {"doc_id": row["doc_id"], "corrected_json": edited_text}
                        approve_resp = requests.post(f"{API_URL}/approve", json=payload, timeout=30)
                        if approve_resp.status_code == 200:
                            # Mark approved so the download button shows in this same run.
                            # The item stays in the queue (approved docs are listed too),
                            # so it won't disappear — only Delete removes it.
                            st.session_state[approved_key] = True
                            st.success("✅ Approved! Download your corrected file below.")
                        else:
                            st.error(f"Approve failed: {approve_resp.text}")

            with col_delete:
                if st.button("🗑️ Delete", key=f"delete_{row['doc_id']}"):
                    try:
                        del_resp = requests.delete(f"{API_URL}/documents/{row['doc_id']}", timeout=30)
                    except requests.exceptions.ConnectionError:
                        st.error(f"Could not reach API at {API_URL}. Is the FastAPI server running?")
                    else:
                        if del_resp.status_code == 200:
                            st.session_state.pop(approved_key, None)
                            st.rerun()  # only Delete refreshes the queue and removes the item
                        else:
                            st.error(f"Delete failed: {del_resp.text}")

            # After approval, download the CORRECTED data — this reflects your edits
            # (e.g. an invoice number changed from 1234 to 1235), not the raw extraction.
            if status == "approved" or st.session_state.get(approved_key):
                base_name = os.path.splitext(row["filename"])[0] or row["doc_id"]
                st.download_button(
                    "⬇️ Download corrected file (JSON)",
                    data=edited_text,
                    file_name=f"{base_name}_corrected.json",
                    mime="application/json",
                    key=f"download_{row['doc_id']}",
                )
