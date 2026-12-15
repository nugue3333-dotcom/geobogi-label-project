import CoreImage
import Vision
import PhotosUI
import SwiftUI
import UniformTypeIdentifiers

enum AppTab: String, CaseIterable, Identifiable {
    case template, data, print, settings
    var id: String { rawValue }
    var title: String {
        switch self {
        case .template: return "템플릿"
        case .data: return "데이터"
        case .print: return "출력"
        case .settings: return "설정"
        }
    }
    var symbol: String {
        switch self {
        case .template: return "square.and.pencil"
        case .data: return "tablecells"
        case .print: return "printer.fill"
        case .settings: return "gearshape.fill"
        }
    }
}

struct AppView: View {
    @State private var selectedTab: AppTab = .template

    var body: some View {
        TabView(selection: $selectedTab) {
            NavigationStack { TemplateEditorView() }
                .tabItem { Label(AppTab.template.title, systemImage: AppTab.template.symbol) }
                .tag(AppTab.template)
            NavigationStack { DatabaseView() }
                .tabItem { Label(AppTab.data.title, systemImage: AppTab.data.symbol) }
                .tag(AppTab.data)
            NavigationStack { PrintView() }
                .tabItem { Label(AppTab.print.title, systemImage: AppTab.print.symbol) }
                .tag(AppTab.print)
            NavigationStack { SettingsView() }
                .tabItem { Label(AppTab.settings.title, systemImage: AppTab.settings.symbol) }
                .tag(AppTab.settings)
        }
        .tint(Brand.green)
        .preferredColorScheme(.light)
    }
}

private struct TemplateEditorView: View {
    @EnvironmentObject private var store: AppStore
    @State private var importing = false
    @State private var exporting = false
    @State private var exportDocument = TransferDocument()

    @State private var showSize = false
    @State private var inspect = false
    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: 20) {
                Button { importing = true } label: { Image(systemName: "folder") }.accessibilityLabel("열기")
                Button {
                    do { exportDocument = TransferDocument(data: try store.exportTemplateData()); exporting = true }
                    catch { store.alertMessage = error.localizedDescription }
                } label: { Image(systemName:"square.and.arrow.down") }.accessibilityLabel("저장")
                Spacer()
                PhotoReader()
                Button { showSize = true } label: { Image(systemName:"ruler") }.accessibilityLabel("용지 크기")
            }.padding(.horizontal).frame(height: 46)
            Divider()
            objectToolbar
            HStack {
                Label("라벨", systemImage:"doc.text").font(.subheadline.bold()).padding(.horizontal,12)
                    .frame(height:32).background(Brand.lime)
                Spacer()
                Text("\(store.template.widthMm, specifier: "%.1f") × \(store.template.heightMm, specifier: "%.1f") mm")
                    .font(.caption.monospacedDigit())
            }.padding(.horizontal,10).background(Brand.border)
            LabelCanvas(store: store, inspect: $inspect)
            HStack {
                if let e = store.selectedElement {
                    VStack(alignment: .leading) {
                        Text(e.kind.title).font(.subheadline.bold())
                        Text("X \(e.xMm, specifier: "%.1f")  Y \(e.yMm, specifier: "%.1f")   \(e.widthMm, specifier: "%.1f") × \(e.heightMm, specifier: "%.1f") mm")
                            .font(.caption.monospacedDigit())
                    }
                    Spacer()
                    Button("속성") { inspect = true }.buttonStyle(.borderedProminent)
                } else {
                    Text("객체를 끌어 이동하고 모서리로 크기를 조절하세요.").font(.footnote)
                    Spacer()
                }
            }.padding(.horizontal,12).frame(minHeight:60)
        }
        .foregroundStyle(Brand.ink)
        .background(Brand.background)
        .navigationTitle("채움랩 라벨디자이너")
        .sheet(isPresented: $showSize) {
            VStack { labelSize; Button("완료") { store.template.normalize(); showSize = false } }.padding()
                .presentationDetents([.medium]).interactiveDismissDisabled()
        }
        .sheet(isPresented: $inspect) {
            ScrollView { selectedInspector.padding(); Button("완료") { inspect = false } }
                .presentationDetents([.medium,.large])
        }
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) {
                Menu {
                    Button("JSON 불러오기", systemImage: "folder") { importing = true }
                    Button("JSON 내보내기", systemImage: "square.and.arrow.up") {
                        do {
                            exportDocument = TransferDocument(data: try store.exportTemplateData())
                            exporting = true
                        } catch { store.alertMessage = error.localizedDescription }
                    }
                    Divider()
                    Button("빈 템플릿", systemImage: "doc", role: .destructive) { store.clearTemplate() }
                } label: { Image(systemName: "ellipsis.circle") }
            }
        }
        .fileImporter(isPresented: $importing, allowedContentTypes: [.json]) { result in
            do {
                let url = try result.get()
                guard url.startAccessingSecurityScopedResource() else {
                    throw MobileValidationError(message: "선택한 파일에 접근할 수 없습니다.")
                }
                defer { url.stopAccessingSecurityScopedResource() }
                try store.importTemplate(data: Data(contentsOf: url))
            } catch { store.alertMessage = error.localizedDescription }
        }
        .fileExporter(isPresented: $exporting, document: exportDocument, contentType: .json, defaultFilename: "chaeumlab-label") { result in
            if case let .failure(error) = result { store.alertMessage = error.localizedDescription }
        }
        .appAlert(store: store)
    }

    private var labelSize: some View {
        Surface(title: "라벨 크기", icon: "ruler") {
            HStack {
                NumberField(title: "가로(mm)", value: $store.template.widthMm, range: 10...300)
                NumberField(title: "세로(mm)", value: $store.template.heightMm, range: 10...300)
            }
        }
    }

    private var objectToolbar: some View {
        HStack(spacing: 0) {
            ForEach([LabelElementKind.text, .barcode, .qr, .line, .box]) { kind in
                Button { store.addElement(kind) } label: {
                    VStack(spacing:4) { Image(systemName:kind.symbol); Text(kind.title).font(.caption) }
                        .frame(maxWidth:.infinity, minHeight:56)
                }
            }
        }.background(.white)
    }

    private var selectedInspector: some View {
        Surface(title: "선택 객체 편집", icon: "slider.horizontal.3") {
            if let element = store.selectedElement {
                TextField("내용 또는 {{DB열}}", text: Binding(
                    get: { element.value },
                    set: { value in store.updateSelected { $0.value = value } }
                ))
                .textFieldStyle(.roundedBorder)
                HStack {
                    NumberField(title: "X", value: binding(\.xMm), range: 0...store.template.widthMm)
                    NumberField(title: "Y", value: binding(\.yMm), range: 0...store.template.heightMm)
                }
                HStack {
                    NumberField(title: "너비", value: binding(\.widthMm), range: 0.5...store.template.widthMm)
                    NumberField(title: "높이", value: binding(\.heightMm), range: 0.5...store.template.heightMm)
                }
                Picker("방향", selection: Binding(
                    get: { element.rotation },
                    set: { value in store.updateSelected { $0.rotation = value } }
                )) {
                    ForEach(ElementRotation.allCases) { Text($0.title).tag($0) }
                }
                .pickerStyle(.segmented)
                HStack {
                    Button { store.moveSelected(deltaX: -1, deltaY: 0) } label: { Image(systemName: "arrow.left") }
                    Button { store.moveSelected(deltaX: 0, deltaY: -1) } label: { Image(systemName: "arrow.up") }
                    Button { store.moveSelected(deltaX: 0, deltaY: 1) } label: { Image(systemName: "arrow.down") }
                    Button { store.moveSelected(deltaX: 1, deltaY: 0) } label: { Image(systemName: "arrow.right") }
                    Spacer()
                    Button(role: .destructive) { store.deleteSelected() } label: { Label("삭제", systemImage: "trash") }
                }
                .buttonStyle(.bordered)
            }
        }
    }

    private func binding(_ keyPath: WritableKeyPath<LabelElement, Double>) -> Binding<Double> {
        Binding(
            get: { store.selectedElement?[keyPath: keyPath] ?? 0 },
            set: { value in store.updateSelected { $0[keyPath: keyPath] = value } }
        )
    }
}

private struct LabelCanvas: View {
    @ObservedObject var store: AppStore
    @Binding var inspect: Bool
    @State private var origin: LabelElement?

    private func drag(_ item: LabelElement, scale: Double, resize: Bool) -> some Gesture {
        DragGesture(minimumDistance: 3, coordinateSpace: .named("desk"))
            .onChanged { change in
                if origin == nil { origin = item; store.selectedElementID = item.id }
                guard let first = origin else { return }
                let dx = change.translation.width / scale
                let dy = change.translation.height / scale
                let page = store.template
                store.updateSelected {
                    if resize {
                        $0.widthMm = min(page.widthMm - first.xMm, max(1, first.widthMm + dx))
                        $0.heightMm = min(page.heightMm - first.yMm, max(1, first.heightMm + dy))
                        if first.kind == .qr {
                            let side = abs(dx) > abs(dy) ? $0.widthMm : $0.heightMm
                            let limit = min(page.widthMm-first.xMm, page.heightMm-first.yMm)
                            $0.widthMm = min(limit, side)
                            $0.heightMm = $0.widthMm
                        }
                        if first.kind == .text { $0.fontSizeMm = first.fontSizeMm * $0.heightMm / max(0.5,first.heightMm) }
                    } else {
                        $0.xMm = first.xMm + dx
                        $0.yMm = first.yMm + dy
                    }
                }
            }.onEnded { _ in origin = nil }
    }

    var body: some View {
        GeometryReader { proxy in
            let w = store.template.widthMm
            let h = store.template.heightMm
            let scale = max(0.1,min((proxy.size.width-56)/w,(proxy.size.height-60)/h))
            ZStack(alignment:.topLeading) {
                RoundedRectangle(cornerRadius:9).fill(.white).shadow(color:Brand.ink.opacity(0.22),radius:1,x:3,y:4)
                    .onTapGesture { store.selectedElementID = nil }
                    .overlay {
                        Canvas { context, _ in
                            context.translateBy(x:24,y:24)
                            let step = scale >= 2.6 ? 10 : (scale >= 1.3 ? 20 : 50)
                            for i in stride(from:0,through:Int(max(w,h)),by:step/10) {
                                let pos = Double(i)*scale
                                let tick: Double = i % step == 0 ? 6 : 3
                                if i <= Int(w) {
                                    context.fill(Path(CGRect(x:pos,y:-tick,width:0.6,height:tick)),with:.color(Brand.ink))
                                }
                                if i <= Int(h) {
                                    context.fill(Path(CGRect(x:-tick,y:pos,width:tick,height:0.6)),with:.color(Brand.ink))
                                }
                            }
                            for i in stride(from:0,through:Int(w),by:step) {
                                let x = Double(i)*scale
                                context.fill(Path(CGRect(x:x,y:0,width:0.5,height:h*scale)),with:.color(Brand.border))
                                context.draw(Text(String(i)).font(.system(size:10)),at:CGPoint(x:x,y:-13))
                            }
                            for i in stride(from:0,through:Int(h),by:step) {
                                let y = Double(i)*scale
                                context.fill(Path(CGRect(x:0,y:y,width:w*scale,height:0.5)),with:.color(Brand.border))
                                context.draw(Text(String(i)).font(.system(size:10)),at:CGPoint(x:-14,y:y))
                            }
                        }.frame(width:w*scale+48,height:h*scale+48).allowsHitTesting(false)
                    }
                ForEach(store.template.elements) { item in
                    let selected = store.selectedElementID == item.id
                    ElementPreview(element:item, selected:selected, scale:scale)
                        .frame(width:item.widthMm*scale,height:item.heightMm*scale)
                        .contentShape(Rectangle())
                        .gesture(drag(item,scale:scale,resize:false))
                        .onTapGesture(count:2) { store.selectedElementID = item.id; inspect = true }
                        .onTapGesture { store.selectedElementID = item.id }
                        .overlay(alignment:.bottomTrailing) {
                            if selected {
                                Rectangle().fill(Color(red:0.03,green:0.52,blue:0.34)).frame(width:12,height:12)
                                    .overlay(Rectangle().stroke(.white,lineWidth:2))
                                    .frame(width:34,height:34).contentShape(Rectangle()).offset(x:17,y:17)
                                    .gesture(drag(item,scale:scale,resize:true))
                            }
                        }
                        .position(x:(item.xMm + item.widthMm/2)*scale,y:(item.yMm + item.heightMm/2)*scale)
                        .zIndex(selected ? 2 : 1)
                }
            }.frame(width:w*scale,height:h*scale)
                .frame(maxWidth:.infinity,maxHeight:.infinity)
                .coordinateSpace(name:"desk")
        }.background(LinearGradient(colors:[Color(red:0.83,green:0.89,blue:0.96),Color(red:0.59,green:0.70,blue:0.82)],startPoint:.top,endPoint:.bottom))
    }
}

private struct ElementPreview: View {
    let element: LabelElement
    let selected: Bool
    let scale: Double
    var body: some View {
        Group {
            switch element.kind {
            case .text:
                Text(element.value).font(.system(size: max(1, element.fontSizeMm * scale)))
                    .frame(maxWidth:.infinity,maxHeight:.infinity,alignment:.topLeading)
            case .barcode, .qr:
                SymbolPreview(value:element.value, qr:element.kind == .qr)
            case .box:
                Rectangle().strokeBorder(.black, lineWidth: max(0.5, element.strokeMm * scale))
            case .line:
                Rectangle().fill(.black).frame(height: max(0.5, element.strokeMm * scale))
            }
        }
        .foregroundStyle(.black)
        .rotationEffect(.degrees(Double(element.rotation.rawValue)))
        .frame(maxWidth:.infinity,maxHeight:.infinity)
        .clipped()
        .overlay(Rectangle().stroke(selected ? Color(red:0.03,green:0.52,blue:0.34) : .clear, lineWidth: 1.5))
    }
}

private struct SymbolPreview: View {
    let value: String
    let qr: Bool
    @State private var bitmap: CGImage?
    private static let context = CIContext()

    private func render() -> CGImage? {
        guard !value.isEmpty, !value.contains("{{"), !value.contains("}}"),
              let bytes = value.data(using: qr ? .utf8 : .ascii),
              let filter = CIFilter(name:qr ? "CIQRCodeGenerator" : "CICode128BarcodeGenerator")
        else { return nil }
        filter.setValue(bytes, forKey:"inputMessage")
        guard let image = filter.outputImage else { return nil }
        return Self.context.createCGImage(image, from:image.extent)
    }

    var body: some View {
        VStack(spacing: 1) {
            if let bitmap {
                let code = Image(decorative:bitmap,scale:1).interpolation(.none).resizable()
                if qr { code.scaledToFit().padding(2) }
                else {
                    code
                    Text(value).font(.system(size:10,design:.monospaced)).lineLimit(1)
                }
            } else {
                Text(value.contains("{{") ? value : "값 확인").font(.caption)
            }
        }
        .background(.white)
        .task(id:value) { bitmap = render() }
    }
}

private struct DatabaseView: View {
    @EnvironmentObject private var store: AppStore
    @State private var importing = false

    var body: some View {
        VStack(spacing: 0) {
            VStack(spacing: 12) {
                BrandHeader(title: "데이터 소스", subtitle: "CSV의 모든 열을 검색하고 출력할 행을 선택합니다.")
                Button { importing = true } label: {
                    Label("CSV 불러오기", systemImage: "tablecells.badge.ellipsis").frame(maxWidth: .infinity)
                }.buttonStyle(.borderedProminent)
                TextField("전체 열 검색", text: $store.searchText)
                    .textFieldStyle(.roundedBorder)
                    .textInputAutocapitalization(.never)
                HStack {
                    Text("검색 \(store.filteredRows.count)건 · 선택 \(store.selectedRowIDs.count)건")
                        .font(.footnote).foregroundStyle(.secondary)
                    Spacer()
                    Button("전체 선택") { store.selectFilteredRows() }
                    Button("선택 해제") { store.clearRowSelection() }
                }.font(.footnote.weight(.semibold))
            }
            .padding()
            List(store.filteredRows) { row in
                Button { store.toggleRow(row) } label: {
                    HStack(alignment: .top, spacing: 12) {
                        Image(systemName: store.selectedRowIDs.contains(row.id) ? "checkmark.square.fill" : "square")
                            .foregroundStyle(store.selectedRowIDs.contains(row.id) ? Brand.green : .secondary)
                        VStack(alignment: .leading, spacing: 5) {
                            ForEach(store.databaseColumns.prefix(4), id: \.self) { column in
                                HStack(alignment: .top) {
                                    Text(column).font(.caption.weight(.semibold)).foregroundStyle(.secondary).frame(width: 72, alignment: .leading)
                                    Text(row.values[column, default: ""]).font(.subheadline).foregroundStyle(Brand.ink)
                                }
                            }
                        }
                    }
                }
                .buttonStyle(.plain)
            }
            .overlay {
                if store.databaseRows.isEmpty {
                    ContentUnavailableView("데이터 없음", systemImage: "tablecells", description: Text("CSV 파일을 불러오면 이곳에서 검색하고 선택할 수 있습니다."))
                }
            }
        }
        .background(Brand.background)
        .navigationTitle("데이터")
        .fileImporter(isPresented: $importing, allowedContentTypes: [.commaSeparatedText, .plainText]) { result in
            do {
                let url = try result.get()
                guard url.startAccessingSecurityScopedResource() else { throw MobileValidationError(message: "CSV 파일에 접근할 수 없습니다.") }
                defer { url.stopAccessingSecurityScopedResource() }
                try store.importCSV(data: Data(contentsOf: url))
            } catch { store.alertMessage = error.localizedDescription }
        }
        .appAlert(store: store)
    }
}

private struct PrintView: View {
    @State private var confirm = false
    @State private var retry = false
    @EnvironmentObject private var store: AppStore
    var body: some View {
        ScrollView {
            VStack(spacing: 16) {
                BrandHeader(title: "무선 출력", subtitle: "선택한 데이터만 같은 매수로 순서대로 전송합니다.")
                Surface(title: "출력 대상", icon: "checklist") {
                    LabeledContent("라벨", value: "\(Int(store.template.widthMm)) × \(Int(store.template.heightMm)) mm")
                    LabeledContent("선택 데이터", value: store.selectedRows.isEmpty ? "템플릿 1건" : "\(store.selectedRows.count)건")
                    Stepper("항목별 \(store.printQuantity)매", value: $store.printQuantity, in: 1...100)
                    HStack {
                        ForEach([1, 3, 5, 10], id: \.self) { value in
                            Button("\(value)매") { store.printQuantity = value }.buttonStyle(.bordered)
                        }
                    }
                }
                Surface(title: "프린터", icon: "wifi") {
                    LabeledContent("장비", value: "\(store.settings.brand.title) · \(store.settings.host):\(store.settings.port)")
                    LabeledContent("상태", value: store.printState.title)
                    if case .sending = store.printState { ProgressView() }
                    Button { Task { await store.testConnection() } } label: {
                        Label("연결 확인", systemImage: "antenna.radiowaves.left.and.right").frame(maxWidth: .infinity)
                    }.buttonStyle(.bordered)
                }
                Button { retry = false; confirm = true } label: {
                    Label("선택 항목 인쇄", systemImage: "printer.fill").frame(maxWidth: .infinity)
                }
                .buttonStyle(.borderedProminent)
                .controlSize(.large)
                .disabled(isSending)
                if case .failed = store.printState, store.canRetry {
                    Button { retry = true; confirm = true } label: {
                        Label("마지막 작업 다시 시도", systemImage: "arrow.clockwise").frame(maxWidth: .infinity)
                    }.buttonStyle(.bordered)
                }
                Text("명령 전송 완료는 네트워크 전송 상태이며 실제 인쇄 완료와는 구분됩니다.")
                    .font(.caption).foregroundStyle(.secondary)
            }.padding()
        }
        .background(Brand.background)
        .confirmationDialog("프린터로 전송할까요?", isPresented: $confirm, titleVisibility: .visible) {
            Button("전송") { Task {
                if retry { await store.retryLastPrint() } else { await store.printSelectedRows() }
            } }
            Button("취소", role: .cancel) {}
        } message: {
            Text("\(store.settings.host) · 항목별 \(store.printQuantity)매. 재시도 전에는 용지가 이미 나왔는지 확인하세요.")
        }
        .navigationTitle("출력")
        .navigationBarTitleDisplayMode(.inline)
        .appAlert(store: store)
    }

    private var isSending: Bool {
        if case .sending = store.printState { return true }
        return false
    }
}

private struct SettingsView: View {
    @EnvironmentObject private var store: AppStore
    var body: some View {
        Form {
            Section {
                BrandHeader(title: "프린터 설정", subtitle: "휴대폰과 프린터를 같은 Wi-Fi에 연결하세요.")
            }
            Section("연결") {
                TextField("프린터 IP", text: $store.settings.host)
                    .textInputAutocapitalization(.never).autocorrectionDisabled()
                TextField("포트", value: $store.settings.port, format: .number).keyboardType(.numberPad)
            }
            Section("프린터") {
                Picker("제조사", selection: $store.settings.brand) { ForEach(PrinterBrand.allCases) { Text($0.title).tag($0) } }
                Picker("해상도", selection: $store.settings.dpi) { ForEach(PrinterDPI.allCases) { Text($0.title).tag($0) } }
                Picker("인쇄 방식", selection: $store.settings.printMethod) { ForEach(PrintMethod.allCases) { Text($0.title).tag($0) } }
            }
            Section("용지와 인쇄후작업") {
                Picker("용지 유형", selection: $store.settings.mediaType) { ForEach(MediaType.allCases) { Text($0.title).tag($0) } }
                TextField("간격(mm)", value: $store.settings.gapMm, format: .number).keyboardType(.decimalPad)
                Picker("인쇄후작업", selection: $store.settings.mediaHandling) {
                    ForEach(allowedHandling) { Text($0.title).tag($0) }
                }
            }
            Section {
                Button { Task { await store.testConnection() } } label: {
                    Label("연결 확인", systemImage: "wifi").frame(maxWidth: .infinity)
                }
            } footer: {
                Text("빅솔론 필러와 세우테크 커터·필러는 공식 모델별 명령이 확인되지 않아 출력 단계에서 차단됩니다.")
            }
        }
        .navigationTitle("설정")
        .onChange(of: store.settings.brand) { _ in
            if !allowedHandling.contains(store.settings.mediaHandling) {
                store.settings.mediaHandling = .tearOff
            }
        }
        .appAlert(store: store)
    }

    private var allowedHandling: [MediaHandling] {
        switch store.settings.brand {
        case .tsc, .zebra: return MediaHandling.allCases
        case .bixolon: return [.tearOff, .cutter]
        case .sewoo: return [.tearOff]
        }
    }
}

private struct BrandHeader: View {
    let title: String
    let subtitle: String
    var body: some View {
        HStack(spacing: 12) {
            ZStack {
                RoundedRectangle(cornerRadius: 10).fill(Brand.ink)
                Text("C·").font(.title2.bold()).foregroundStyle(.white)
                Circle().fill(Brand.lime).frame(width: 6, height: 6).offset(x: 10, y: 4)
            }.frame(width: 48, height: 48)
            VStack(alignment: .leading, spacing: 3) {
                Text("채움LAB").font(.caption.weight(.semibold)).foregroundStyle(Brand.green)
                Text(title).font(.title2.bold()).foregroundStyle(Brand.ink)
                Text(subtitle).font(.caption).foregroundStyle(.secondary)
            }
            Spacer()
        }
    }
}

private struct Surface<Content: View>: View {
    let title: String
    let icon: String
    @ViewBuilder var content: Content
    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Label(title, systemImage: icon).font(.headline).foregroundStyle(Brand.ink)
            content
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(16)
        .background(.white)
        .clipShape(RoundedRectangle(cornerRadius: 12, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: 12).stroke(Brand.border))
    }
}

private struct NumberField: View {
    let title: String
    @Binding var value: Double
    let range: ClosedRange<Double>
    var body: some View {
        VStack(alignment: .leading, spacing: 5) {
            Text(title).font(.caption.weight(.semibold)).foregroundStyle(.secondary)
            TextField(title, value: $value, format: .number.precision(.fractionLength(0...2)))
                .keyboardType(.decimalPad).textFieldStyle(.roundedBorder)
                .onChange(of: value) { newValue in
                    value = min(max(newValue, range.lowerBound), range.upperBound)
                }
        }
    }
}

private struct SoftButtonStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.subheadline.weight(.semibold))
            .foregroundStyle(Brand.ink)
            .padding(.vertical, 11).padding(.horizontal, 10)
            .background(configuration.isPressed ? Brand.green.opacity(0.16) : Brand.background)
            .clipShape(RoundedRectangle(cornerRadius: 8))
    }
}

private enum Brand {
    static let ink = Color(red: 0.06, green: 0.10, blue: 0.12)
    static let green = Color(red: 0.06, green: 0.35, blue: 0.68)
    static let lime = Color(red: 1, green: 0.91, blue: 0.67)
    static let background = Color(red: 0.92, green: 0.95, blue: 0.99)
    static let border = Color(red:0.80,green:0.86,blue:0.93)
}

private extension View {
    func appAlert(store: AppStore) -> some View {
        alert("확인", isPresented: Binding(
            get: { store.alertMessage != nil },
            set: { if !$0 { store.alertMessage = nil } }
        )) {
            Button("닫기") { store.alertMessage = nil }
        } message: {
            Text(store.alertMessage ?? "")
        }
    }
}

#Preview {
    AppView().environmentObject(AppStore())
}

private struct PhotoReader: View {
    @EnvironmentObject private var store: AppStore
    @State private var photo: PhotosPickerItem?
    @State private var lines: [String] = []
    @State private var candidate = ""
    @State private var loading = false
    @State private var reviewing = false

    var body: some View {
        PhotosPicker(selection: $photo, matching: .images) {
            Label(loading ? "문자 인식 중…" : "사진 OCR", systemImage: "text.viewfinder")
        }
        .disabled(loading)
        .onChange(of: photo) { _, choice in
            guard let choice else { return }
            loading = true
            Task {
                defer { loading = false; photo = nil }
                do {
                    guard let data = try await choice.loadTransferable(type: Data.self) else {
                        throw MobileValidationError(message: "사진을 읽지 못했습니다.")
                    }
                    let values = try await Task.detached(priority: .userInitiated) {
                        let request = VNRecognizeTextRequest()
                        request.recognitionLevel = .accurate
                        request.automaticallyDetectsLanguage = true
                        request.usesLanguageCorrection = false
                        try VNImageRequestHandler(data: data, options: [:]).perform([request])
                        return request.results?.compactMap { $0.topCandidates(1).first?.string } ?? []
                    }.value
                    guard let first = values.first else {
                        throw MobileValidationError(message: "문자를 찾지 못했습니다.")
                    }
                    lines = values
                    candidate = first
                    reviewing = true
                } catch { store.alertMessage = error.localizedDescription }
            }
        }
        .sheet(isPresented: $reviewing) {
            NavigationStack {
                Form {
                    Section("원본과 비교하고 수정하세요") { TextField("인식 결과", text: $candidate) }
                    Section("인식한 줄 선택") {
                        ForEach(lines.indices, id: \.self) { i in
                            Button(lines[i]) { candidate = lines[i] }
                        }
                    }
                }
                .navigationTitle("문자 확인")
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) { Button("취소") { reviewing = false } }
                    ToolbarItem(placement: .confirmationAction) {
                        Button("추가") {
                            store.addElement(.text)
                            store.updateSelected { $0.value = candidate; $0.field = "" }
                            reviewing = false
                        }.disabled(candidate.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                    }
                }
            }
        }
    }
}
