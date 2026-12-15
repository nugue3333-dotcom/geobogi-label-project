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
