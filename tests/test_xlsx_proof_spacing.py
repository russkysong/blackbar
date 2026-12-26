"""Font fallback may omit Hangul spaces; it must not hide omitted cell content."""
import pytest
from openpyxl import Workbook

from redactor.office import convert, proof_backends


@pytest.mark.parametrize('cells,proof,accepted', [
    (['Public. 공개 계약 조항을 유지합니다. Done.'], 'Public. 공개계약조항을유지합니다. Done.', True),
    (['공개계약조항을유지합니다.'], '공개 계약 조항을 유지합니다.', False),
    (['공개 계약', '공개계약'], '공개계약\n공개 계약', True),
    (['공개 계약', '공개계약'], '공개계약', False),
    (['공개 계약 조항을 유지합니다.'], '공개조항을유지합니다.', False),
    (['New York 공개 계약'], 'NewYork 공개계약', False),
    (['김민준 contact'], 'contact', False),
    (['김민준', '김민', '준'], '김민\n준', False),
    (['김 민', '김민준'], '김민준', False),
    (['김 민'], '김민준', False),
    (['공개 계약'], '비공개계약서', False),
])
def test_xlsx_proof_tolerates_only_hangul_spacing(tmp_path, cells, proof, accepted):
    source = tmp_path / 'source.xlsx'
    workbook = Workbook()
    for text in cells:
        workbook.active.append([text])
    workbook.save(source)
    output = tmp_path / 'proof.pdf'
    convert.write_native_proof_pdf(proof, output)
    if accepted:
        proof_backends._require_xlsx_cells_in_proof(source, output)
    else:
        with pytest.raises(convert.ConversionError, match='omitted spreadsheet text'):
            proof_backends._require_xlsx_cells_in_proof(source, output)
