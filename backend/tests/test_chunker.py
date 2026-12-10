from app.ingest.chunker import process_chunks

def test_process_chunks():
    pages_data = [{"page_number": 1, "text": "Hello world " * 100}]
    meta = {"textbook_name": "TestBook", "standard": "Std_10", "subject": "Science"}
    chunks = process_chunks(pages_data, meta)
    
    assert len(chunks) > 0
    assert chunks[0]["metadata"]["subject"] == "Science"
    assert chunks[0]["metadata"]["page_number"] == 1
