import Foundation
var label = LabelTemplate.blank
var element = LabelElement.make(.barcode, index: 0)
element.value = "{{SKU}}"
label.elements.append(element)
for brand in [PrinterBrand.tsc, .bixolon, .zebra] {
    var settings = PrinterSettings()
    settings.brand = brand
    let result = try LabelCommandRenderer.render(settings: settings, template: label, dataRow: ["SKU":"00123"], quantity: 1)
    precondition(result.text.contains("00123"))
    for value in ["","AB한","a\nb","{{SKU}}"] {
        do {
            _ = try LabelCommandRenderer.render(settings: settings, template: label, dataRow: ["SKU":value], quantity: 1)
            fatalError("invalid data accepted")
        } catch is MobileValidationError {}
    }
}
print("IOS_COMMANDS_OK")

for attr in ["\"printable\":false", "\"locked\":true", "\"reverse\":true", "\"review_source\":\"btw\"",
             "\"serialization\":{\"mode\":\"increase\"}", "\"prefix\":\"X\""] {
    let data = Data("{\"elements\":[{\"text\":\"KEEP_ON_PC\",\(attr)}]}".utf8)
    do {
        _ = try JSONDecoder().decode(LabelTemplate.self, from: data)
        fatalError("unsupported PC property accepted")
    } catch is MobileValidationError {}
}
let saved = try JSONEncoder().encode(label)
let decoded = try JSONDecoder().decode(LabelTemplate.self, from: saved)
precondition(decoded.elements.count == 1)
do {
    _ = try LabelCommandRenderer.render(settings: PrinterSettings(), template: decoded,
                                       dataRow: ["SKU":"{{OTHER}}", "OTHER":"123"], quantity: 1)
    fatalError("a DB cell was treated as a template")
} catch is MobileValidationError {}
print("IOS_PROTECTED_TEMPLATE_OK")
