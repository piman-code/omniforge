import AppKit
import WebKit
import Foundation
import Darwin
import CryptoKit
import UserNotifications

struct NativeCandidateWork {
    static func isActive(_ payload: [String: Any]) -> Bool {
        let workers = payload["owned_workers"] as? [[String: Any]] ?? []
        return workers.contains {
            guard let identity = $0["id"] as? String,
                  identity == "quality-candidates" || identity == "engine-tools" else { return false }
            return $0["worker_active"] as? Bool == true
        }
    }
}

struct NativeConfig: Decodable {
    let schema: String?
    let python: String
    let candidate_root: String
    let entrypoint_sha256: String
    let code_sha256: String
    let portable_manifest_sha256: String?
    let preserved_state_sha256: String?
    let state_root: String
    let state_project_root: String
    let synthetic_input_root: String
    let evidence_root: String
    let downloads_root: String
    let output_root: String
    let lock_path: String
    let user_folder_selection: Bool?

    var portable: Bool { schema == "omniforge.native-portable.v1" }
    var preservedState: Bool { portable && preserved_state_sha256 != nil }
    var preparationRoot: String { NSHomeDirectory()+"/Library/Application Support/OmniForge" }

    func resolved(resources: URL, home: String) throws -> NativeConfig {
        guard schema == nil || portable else { throw PortableConfigError("PORTABLE_CONFIG_SCHEMA_INVALID") }
        guard portable else { return self }
        let resourceRoot = resources.standardizedFileURL.path
        let homeRoot = URL(fileURLWithPath:home).standardizedFileURL.path
        try Self.validateDirectoryPath(resourceRoot)
        try Self.validateDirectoryPath(homeRoot)
        let dataRoot = homeRoot + "/Library/Application Support/OmniForge"
        func expand(_ value:String) throws -> String {
            guard !value.contains("\u{0}"), !value.split(separator:"/",omittingEmptySubsequences:false).contains(".."), !value.split(separator:"/",omittingEmptySubsequences:false).contains(".") else { throw PortableConfigError("PORTABLE_CONFIG_PATH_INVALID") }
            let result:String
            if value.hasPrefix("${RESOURCES}/") { result=resourceRoot+String(value.dropFirst("${RESOURCES}".count)) }
            else if value.hasPrefix("${HOME}/") { result=homeRoot+String(value.dropFirst("${HOME}".count)) }
            else { result=value }
            guard result.hasPrefix("/"), !result.contains("${"), URL(fileURLWithPath:result).standardizedFileURL.path == result else { throw PortableConfigError("PORTABLE_CONFIG_PATH_INVALID") }
            return result
        }
        let pythonPath=try expand(python), candidate=try expand(candidate_root)
        guard candidate == resourceRoot+"/candidate", pythonPath.hasPrefix(resourceRoot+"/runtime/python/") else { throw PortableConfigError("PORTABLE_CONFIG_BUNDLE_SCOPE_INVALID") }
        try Self.validateDirectoryPath(candidate)
        try Self.validateDirectoryPath(resourceRoot+"/runtime/python")
        let pythonResolved=URL(fileURLWithPath:pythonPath).resolvingSymlinksInPath().path
        guard pythonResolved.hasPrefix(resourceRoot+"/runtime/python/") else { throw PortableConfigError("PORTABLE_PYTHON_SYMLINK_ESCAPE") }
        let stateProject=try expand(state_project_root), state=try expand(state_root), input=try expand(synthetic_input_root), logs=try expand(evidence_root), downloads=try expand(downloads_root), output=try expand(output_root), lock=try expand(lock_path)
        if let preservedPin=preserved_state_sha256 {
            guard preservedPin.range(of:"^[a-f0-9]{64}$",options:.regularExpression) != nil else { throw PortableConfigError("PORTABLE_PRESERVED_STATE_INVALID") }
            let preservedURL=resources.appendingPathComponent("preserved-state.json")
            try Self.validateDirectoryPath(preservedURL.path)
            let bytes=try PortablePayloadVerifier.pinnedManifest(preservedURL,pin:preservedPin,maximumBytes:64*1024)
            guard let receipt=try JSONSerialization.jsonObject(with:bytes) as? [String:Any],receipt["schema"] as? String=="omniforge.preserved-state.v1",receipt["approved_home"] as? String==homeRoot,let binding=receipt["binding"] as? [String:String] else { throw PortableConfigError("PORTABLE_PRESERVED_STATE_INVALID") }
            let expected=["state_project_root":stateProject,"state_root":state,"synthetic_input_root":input,"evidence_root":logs,"downloads_root":downloads,"output_root":output,"lock_path":lock]
            guard binding==expected,stateProject==homeRoot+"/Projects/omniforge",state.hasPrefix(stateProject+"/.local-runs/"),input.hasPrefix(stateProject+"/.local-runs/"),URL(fileURLWithPath:state).lastPathComponent=="state",URL(fileURLWithPath:input).lastPathComponent=="inputs",state != input,logs==stateProject+"/.omniforge/runtime/logs",downloads==homeRoot+"/Downloads/OmniForge",output==stateProject+"/.omniforge/runtime/outputs",lock==stateProject+"/.omniforge/runtime/native.lock" else { throw PortableConfigError("PORTABLE_PRESERVED_STATE_INVALID") }
            for path in [stateProject,state,input] {
                var directory:ObjCBool=false
                guard FileManager.default.fileExists(atPath:path,isDirectory:&directory),directory.boolValue else { throw PortableConfigError("PORTABLE_PRESERVED_STATE_MISSING") }
            }
        } else {
            var unusedReceipt=stat()
            let preservedPath=resources.appendingPathComponent("preserved-state.json").path
            guard preservedPath.withCString({Darwin.lstat($0,&unusedReceipt)}) != 0,errno==ENOENT else { throw PortableConfigError("PORTABLE_PRESERVED_STATE_INVALID") }
            guard stateProject==dataRoot, state==dataRoot+"/.local-runs/web", input==dataRoot+"/.local-runs/inputs", logs==dataRoot+"/logs", downloads==homeRoot+"/Downloads/OmniForge", output==dataRoot+"/outputs", lock==dataRoot+"/native.lock" else { throw PortableConfigError("PORTABLE_CONFIG_DATA_SCOPE_INVALID") }
        }
        for path in [dataRoot,stateProject,state,input,logs,downloads,output,lock] { try Self.validateDirectoryPath(path) }
        guard entrypoint_sha256.range(of:"^[a-f0-9]{64}$",options:.regularExpression) != nil, code_sha256.range(of:"^[a-f0-9]{64}$",options:.regularExpression) != nil, let manifestPin=portable_manifest_sha256,manifestPin.range(of:"^[a-f0-9]{64}$",options:.regularExpression) != nil else { throw PortableConfigError("PORTABLE_CONFIG_PIN_INVALID") }
        return NativeConfig(schema:schema,python:pythonPath,candidate_root:candidate,entrypoint_sha256:entrypoint_sha256,code_sha256:code_sha256,portable_manifest_sha256:manifestPin,preserved_state_sha256:preserved_state_sha256,state_root:state,state_project_root:stateProject,synthetic_input_root:input,evidence_root:logs,downloads_root:downloads,output_root:output,lock_path:lock,user_folder_selection:user_folder_selection)
    }

    static func validateDirectoryPath(_ path:String) throws {
        let url=URL(fileURLWithPath:path).standardizedFileURL
        guard path.hasPrefix("/"),url.path==path else { throw PortableConfigError("PORTABLE_CONFIG_PATH_INVALID",diagnosticPath:path) }
        var current=url
        while current.path != "/" {
            // lstat checks existing ancestors and dangling links without resolving
            // absent first-run directories. Foundation may shorten missing tails.
            var metadata=stat()
            let inspected=current.path.withCString { Darwin.lstat($0,&metadata) }
            if inspected==0 {
                guard (metadata.st_mode & mode_t(S_IFMT)) != mode_t(S_IFLNK) else { throw PortableConfigError("PORTABLE_CONFIG_SYMLINK_ROOT",diagnosticPath:current.path) }
            } else if errno != ENOENT && errno != ENOTDIR { throw PortableConfigError("PORTABLE_CONFIG_PATH_INVALID",diagnosticPath:current.path) }
            current=current.deletingLastPathComponent()
        }
    }
}

struct PortableConfigError: Error {
    let code:String
    let diagnosticPath:String?
    init(_ value:String,diagnosticPath:String? = nil) { code=value;self.diagnosticPath=diagnosticPath }
}

enum PortablePayloadVerifier {
    static func hex(_ bytes:Data) -> String { bytes.map { String(format:"%02x",$0) }.joined() }
    static func metadata(_ url:URL) throws -> stat {
        var info=stat()
        guard url.path.withCString({ Darwin.lstat($0,&info) })==0 else { throw PortableConfigError("PORTABLE_PAYLOAD_CHANGED") }
        return info
    }
    static func digest(_ url:URL) throws -> Data {
        let fd=url.path.withCString { Darwin.open($0,O_RDONLY|O_NOFOLLOW) }
        guard fd>=0 else { throw PortableConfigError("PORTABLE_PAYLOAD_CHANGED") }
        let handle=FileHandle(fileDescriptor:fd,closeOnDealloc:true)
        defer { try? handle.close() }
        var info=stat()
        guard fstat(fd,&info)==0,(info.st_mode & mode_t(S_IFMT))==mode_t(S_IFREG) else { throw PortableConfigError("PORTABLE_PAYLOAD_CHANGED") }
        var hash=SHA256()
        while let chunk=try handle.read(upToCount:1024*1024),!chunk.isEmpty { hash.update(data:chunk) }
        return Data(hash.finalize())
    }
    static func relative(_ name:String) -> Bool {
        !name.isEmpty && !name.hasPrefix("/") && !name.contains("\\") && !name.contains("\u{0}") && !name.split(separator:"/",omittingEmptySubsequences:false).contains(where:{ $0.isEmpty || $0=="." || $0==".." })
    }
    static func pinnedManifest(_ url:URL,pin:String,maximumBytes:Int = 64*1024*1024) throws -> Data {
        let fd=url.path.withCString { Darwin.open($0,O_RDONLY|O_NOFOLLOW) }
        guard fd>=0 else { throw PortableConfigError("PORTABLE_MANIFEST_CHANGED") }
        let handle=FileHandle(fileDescriptor:fd,closeOnDealloc:true)
        defer { try? handle.close() }
        var info=stat()
        guard fstat(fd,&info)==0,(info.st_mode & mode_t(S_IFMT))==mode_t(S_IFREG),info.st_size<=maximumBytes else { throw PortableConfigError("PORTABLE_MANIFEST_CHANGED") }
        var hash=SHA256(),bytes=Data()
        while let chunk=try handle.read(upToCount:1024*1024),!chunk.isEmpty {
            guard bytes.count+chunk.count<=maximumBytes else { throw PortableConfigError("PORTABLE_MANIFEST_CHANGED") }
            hash.update(data:chunk);bytes.append(chunk)
        }
        guard hex(Data(hash.finalize()))==pin else { throw PortableConfigError("PORTABLE_MANIFEST_CHANGED") }
        return bytes
    }
    static func walk(_ root:URL) throws -> [URL] {
        try NativeConfig.validateDirectoryPath(root.path)
        guard let enumerator=FileManager.default.enumerator(at:root,includingPropertiesForKeys:nil,options:[],errorHandler:{ _,_ in false }) else { throw PortableConfigError("PORTABLE_PAYLOAD_CHANGED") }
        var urls=[URL]()
        while let url=enumerator.nextObject() as? URL {
            let info=try metadata(url),kind=info.st_mode & mode_t(S_IFMT)
            guard kind==mode_t(S_IFREG) || kind==mode_t(S_IFLNK) || kind==mode_t(S_IFDIR) else { throw PortableConfigError("PORTABLE_PAYLOAD_CHANGED") }
            urls.append(url)
            if kind==mode_t(S_IFLNK) { enumerator.skipDescendants() }
        }
        return urls
    }
    static func verify(_ config:NativeConfig,resources:URL) throws -> [String:Any] {
        guard config.portable,let pin=config.portable_manifest_sha256 else { throw PortableConfigError("PORTABLE_CONFIG_PIN_INVALID") }
        try NativeConfig.validateDirectoryPath(resources.path)
        let manifestURL=resources.appendingPathComponent("portable-payload.json")
        try NativeConfig.validateDirectoryPath(manifestURL.path)
        let manifestBytes=try pinnedManifest(manifestURL,pin:pin)
        guard let manifest=try JSONSerialization.jsonObject(with:manifestBytes) as? [String:Any],manifest["schema"] as? String=="omniforge.portable-payload.v1",manifest["platform"] as? String=="Darwin" else { throw PortableConfigError("PORTABLE_MANIFEST_CHANGED") }
        #if arch(arm64)
        let architecture="arm64"
        #elseif arch(x86_64)
        let architecture="x86_64"
        #else
        let architecture="unsupported"
        #endif
        guard manifest["architecture"] as? String==architecture else { throw PortableConfigError("PORTABLE_CPU_MISMATCH") }
        guard let minimum=manifest["minimum_macos"] as? String,minimum.range(of:"^[0-9]+\\.[0-9]+(?:\\.[0-9]+)?$",options:.regularExpression) != nil else { throw PortableConfigError("PORTABLE_MANIFEST_CHANGED") }
        let minimumParts=minimum.split(separator:".")
        let parts=minimumParts.compactMap{Int($0)}
        guard parts.count==minimumParts.count,parts.allSatisfy({$0<=9999}) else { throw PortableConfigError("PORTABLE_MANIFEST_CHANGED") }
        let os=ProcessInfo.processInfo.operatingSystemVersion
        guard ProcessInfo.processInfo.isOperatingSystemAtLeast(OperatingSystemVersion(majorVersion:parts[0],minorVersion:parts[1],patchVersion:parts.count>2 ? parts[2] : 0)) else { throw PortableConfigError("PORTABLE_MACOS_TOO_OLD") }
        guard os.majorVersion>0 else { throw PortableConfigError("PORTABLE_MACOS_TOO_OLD") }
        let candidate=URL(fileURLWithPath:config.candidate_root)
        try NativeConfig.validateDirectoryPath(candidate.path)
        let entry=candidate.appendingPathComponent("run_omniforge.py")
        let sourcePrefix=candidate.path+"/omniforge/"
        for file in try walk(candidate) {
            let kind=try metadata(file).st_mode & mode_t(S_IFMT)
            guard kind != mode_t(S_IFLNK),!["pyc","pyd","so","dylib","pth"].contains(file.pathExtension) else { throw PortableConfigError("PORTABLE_CODE_CHANGED") }
            if kind==mode_t(S_IFREG),file.pathExtension=="py",file.path != entry.path,!file.path.hasPrefix(sourcePrefix) { throw PortableConfigError("PORTABLE_CODE_CHANGED") }
        }
        try NativeConfig.validateDirectoryPath(entry.path)
        guard hex(try digest(entry))==config.entrypoint_sha256 else { throw PortableConfigError("PORTABLE_ENTRYPOINT_CHANGED") }
        let codeRoot=candidate.appendingPathComponent("omniforge"),codeFiles=try walk(codeRoot)
        var fingerprint=SHA256()
        for file in codeFiles.sorted(by:{ $0.path<$1.path }) {
            let info=try metadata(file),kind=info.st_mode & mode_t(S_IFMT)
            guard kind != mode_t(S_IFLNK),!["pyc","pyd","so","dylib"].contains(file.pathExtension) else { throw PortableConfigError("PORTABLE_CODE_CHANGED") }
            if kind==mode_t(S_IFREG),["py","js","mjs","html","css"].contains(file.pathExtension) {
                let name=String(file.path.dropFirst(candidate.path.count+1))
                fingerprint.update(data:Data(name.utf8));fingerprint.update(data:try digest(file))
            }
        }
        guard hex(Data(fingerprint.finalize()))==config.code_sha256 else { throw PortableConfigError("PORTABLE_CODE_CHANGED") }
        guard let records=manifest["files"] as? [[String:Any]],!records.isEmpty else { throw PortableConfigError("PORTABLE_PAYLOAD_CHANGED") }
        let runtime=resources.appendingPathComponent("runtime")
        try NativeConfig.validateDirectoryPath(runtime.path)
        var expected=Set<String>()
        for row in records {
            guard let name=row["path"] as? String,relative(name),name.hasPrefix("runtime/"),expected.insert(name).inserted else { throw PortableConfigError("PORTABLE_PAYLOAD_CHANGED") }
            let url=resources.appendingPathComponent(name),info=try metadata(url),kind=info.st_mode & mode_t(S_IFMT)
            if let target=row["symlink"] as? String {
                let components=name.split(separator:"/")
                guard components.count>=3,["python","java","node","libreoffice"].contains(String(components[1])),kind==mode_t(S_IFLNK),!target.contains("\u{0}"),try FileManager.default.destinationOfSymbolicLink(atPath:url.path)==target else { throw PortableConfigError("PORTABLE_PAYLOAD_CHANGED") }
                let component=resources.appendingPathComponent("runtime/"+components[1])
                try NativeConfig.validateDirectoryPath(component.path)
                let resolved=url.resolvingSymlinksInPath()
                guard resolved.path.hasPrefix(component.path+"/"),FileManager.default.fileExists(atPath:resolved.path) else { throw PortableConfigError("PORTABLE_PAYLOAD_CHANGED") }
            } else {
                try NativeConfig.validateDirectoryPath(url.path)
                guard kind==mode_t(S_IFREG),let hash=row["sha256"] as? String,hex(try digest(url))==hash else { throw PortableConfigError("PORTABLE_PAYLOAD_CHANGED") }
                if let size=row["size"] as? NSNumber { guard size.int64Value==info.st_size else { throw PortableConfigError("PORTABLE_PAYLOAD_CHANGED") } }
                if let mode=row["mode"] as? NSNumber { guard mode.uint32Value==UInt32(info.st_mode & 0o7777) else { throw PortableConfigError("PORTABLE_PAYLOAD_CHANGED") } }
            }
        }
        var actual=Set<String>()
        for url in try walk(runtime) {
            let kind=try metadata(url).st_mode & mode_t(S_IFMT)
            if kind != mode_t(S_IFDIR) { actual.insert(String(url.path.dropFirst(resources.path.count+1))) }
        }
        guard actual==expected else { throw PortableConfigError("PORTABLE_UNTRACKED_PAYLOAD") }
        return ["files_verified":expected.count,"schema":"omniforge.portable-payload.v1","child_started":false]
    }
}

func portableErrorMessage(_ code:String) -> String {
    switch code {
    case "PORTABLE_CONFIG_SCHEMA_INVALID","PORTABLE_CONFIG_PATH_INVALID","PORTABLE_CONFIG_BUNDLE_SCOPE_INVALID","PORTABLE_CONFIG_DATA_SCOPE_INVALID","PORTABLE_CONFIG_PIN_INVALID","PORTABLE_CONFIG_SYMLINK_ROOT","PORTABLE_PYTHON_SYMLINK_ESCAPE","PORTABLE_PRESERVED_STATE_INVALID","PORTABLE_PRESERVED_STATE_MISSING": return "앱의 실행 설정이나 저장 경로를 안전하게 확인하지 못했습니다. 앱에 포함된 설정을 확인해 주세요."
    case "PORTABLE_CPU_MISMATCH","PORTABLE_RUNTIME_ARCH_MISMATCH","PORTABLE_ARCH_UNSUPPORTED": return "이 맥의 CPU에 맞는 실행 도구가 아닙니다. 이 맥에 맞는 OmniForge 앱이 필요합니다."
    case "PORTABLE_MACOS_TOO_OLD","PORTABLE_RUNTIME_MACOS_UNSUPPORTED": return "이 맥의 macOS 버전에서 실행할 수 없는 도구입니다. 지원되는 macOS와 앱 버전을 확인해 주세요."
    case "PORTABLE_PAYLOAD_CHANGED","PORTABLE_UNTRACKED_PAYLOAD","PORTABLE_MANIFEST_CHANGED","PORTABLE_CODE_CHANGED","PORTABLE_ENTRYPOINT_CHANGED","PORTABLE_LIBRARY_VERSION_CHANGED","PORTABLE_ENGINE_INTEGRITY_MISMATCH": return "앱에 포함된 실행 파일이나 엔진이 없거나 변경되었습니다. 확인된 앱으로 다시 준비해 주세요."
    case "PORTABLE_ENGINE_START_FAILED": return "앱에 포함된 변환 엔진을 실행하지 못했습니다. 변환은 시작하지 않았습니다."
    case "PORTABLE_JAVA_START_FAILED": return "앱에 포함된 PDF 실행 도구를 시작하지 못했습니다. 변환은 시작하지 않았습니다."
    case "PORTABLE_PYTHON_NOT_BUNDLED": return "앱에 포함된 Python 실행 도구를 확인하지 못했습니다. 별도 설치 없이 사용할 수 있는 확인된 앱이 필요합니다."
    case "PORTABLE_SETUP_OUTPUT_INVALID": return "엔진 준비 결과를 확인하지 못했습니다. 변환은 시작하지 않았습니다."
    case "PORTABLE_SETUP_START_FAILED": return "앱에 포함된 실행 도구를 시작하지 못했습니다. 변환은 시작하지 않았습니다."
    case "PORTABLE_DATA_DIRECTORY_UNAVAILABLE": return "앱의 작업 폴더에 접근하거나 저장할 수 없습니다. 기존 문서와 결과는 보존됩니다."
    default: return "앱에 포함된 변환 엔진을 준비하지 못했습니다. 변환은 시작하지 않았습니다."
    }
}

enum NativeStatusIdentity {
    static func checks(_ payload:[String:Any],config c:NativeConfig,owner:String,backendPID:Int,parentPID:Int) -> [String:Bool] {
        func boolean(_ value:Any?)->Bool? {
            guard let number=value as? NSNumber,CFGetTypeID(number)==CFBooleanGetTypeID() else { return nil }
            return number.boolValue
        }
        func canonical(_ value:String)->String {
            // Python status resolves filesystem paths with POSIX semantics.
            // Resolve both sides: case-insensitive APFS may preserve a folder's
            // spelling differently from Python/config strings (Omniforge/F).
            if let resolved=value.withCString({ Darwin.realpath($0,nil) }) {
                defer { Darwin.free(resolved) };return String(cString:resolved)
            }
            return URL(fileURLWithPath:value).standardizedFileURL.path
        }
        func matches(_ key:String,_ expected:String)->Bool {
            guard let received=payload[key] as? String,received.hasPrefix("/"),!received.contains("\u{0}") else { return false }
            return canonical(received)==canonical(expected)
        }
        return ["schema":payload["schema"] as? String=="omniforge.native-session.v1",
                "nonce":payload["nonce"] as? String==owner,"pid":payload["pid"] as? Int==backendPID,
                "parent_pid":payload["parent_pid"] as? Int==parentPID,
                "candidate_root":matches("candidate_root",c.candidate_root),
                "state_root":matches("state_root",c.state_root),
                "state_project_root":matches("state_project_root",c.state_project_root),
                "synthetic_input_root":matches("synthetic_input_root",c.synthetic_input_root),
                "entrypoint_sha256":payload["entrypoint_sha256"] as? String==c.entrypoint_sha256,
                "code_sha256":payload["code_sha256"] as? String==c.code_sha256,
                "worker_active_type":boolean(payload["worker_active"]) != nil,"auto_resume":boolean(payload["auto_resume"])==false]
    }
}

// BEGIN NewFolderRules (tests/test_native_new_folder.py compiles this block on its own)
// [새 폴더] in the folder picker: one plain name, created only inside the allowed root. The parent is reopened
// component by component from the root without following links, so a folder swapped for a link is refused, and
// mkdirat never replaces anything that already exists. Nothing is ever deleted here.
enum NewFolderRules {
    static func trimmed(_ raw:String) -> String { raw.trimmingCharacters(in:.whitespaces) }
    static func nameError(_ raw:String) -> String? {
        let name=trimmed(raw)
        if name.isEmpty { return "새 폴더 이름을 입력하세요." }
        if name.unicodeScalars.contains(where:{ $0.value < 32 || $0.value == 127 || CharacterSet.newlines.contains($0) }) { return "이름에 줄바꿈이나 쓸 수 없는 문자가 있어요." }
        if name.contains("/") || name.contains(":") { return "이름에 / 나 : 는 쓸 수 없어요." }
        if name == "." || name == ".." { return "‘.’과 ‘..’은 폴더 이름으로 쓸 수 없어요." }
        if name.hasPrefix(".") { return "점(.)으로 시작하는 이름은 숨김 폴더가 되어 목록에 보이지 않아요. 다른 이름을 쓰세요." }
        if name.utf8.count > 255 { return "이름이 너무 길어요. 더 짧게 지어 주세요." }
        return nil
    }
    static func create(name raw:String,in parent:String,root:String) -> (path:String?,error:String?) {
        if let problem=nameError(raw) { return (nil,problem) }
        let name=trimmed(raw),base=URL(fileURLWithPath:root).standardizedFileURL.path,folder=URL(fileURLWithPath:parent).standardizedFileURL.path
        let prefix=base.hasSuffix("/") ? base : base+"/"
        guard folder==base || folder.hasPrefix(prefix) else { return (nil,"허용된 폴더 밖에는 새 폴더를 만들 수 없어요.") }
        let parts=folder==base ? [] : folder.dropFirst(prefix.count).split(separator:"/",omittingEmptySubsequences:false).map(String.init)
        guard !parts.contains(where:{ $0 == "." || $0 == ".." || $0.isEmpty }) else { return (nil,"허용된 폴더 밖에는 새 폴더를 만들 수 없어요.") }
        var fd=open(base,O_RDONLY|O_DIRECTORY|O_CLOEXEC)
        guard fd >= 0 else { return (nil,"폴더에 접근할 수 없어요. 접근 권한을 확인하세요.") }
        for part in parts {
            let next=openat(fd,part,O_RDONLY|O_DIRECTORY|O_NOFOLLOW|O_CLOEXEC); close(fd)
            guard next >= 0 else { return (nil,"지금 보고 있는 폴더가 바뀌었거나 바로가기라 새 폴더를 만들지 않았어요.") }
            fd=next
        }
        defer { close(fd) }
        if mkdirat(fd,name,0o755) != 0 {
            switch errno {
            case EEXIST: return (nil,"같은 이름의 폴더나 파일이 이미 있어요. 다른 이름을 쓰세요.")
            case EACCES,EPERM,EROFS: return (nil,"이 폴더에는 새 폴더를 만들 수 없어요. 쓰기 권한을 확인하세요.")
            case ENOSPC,EDQUOT: return (nil,"디스크 공간이 부족해 새 폴더를 만들지 못했어요.")
            case ENAMETOOLONG: return (nil,"이름이 너무 길어요. 더 짧게 지어 주세요.")
            default: return (nil,"새 폴더를 만들지 못했어요. 폴더 위치와 접근 권한을 확인하세요.")
            }
        }
        return ((folder=="/" ? "" : folder)+"/"+name,nil)
    }
}
// END NewFolderRules

// BEGIN SourceSelectionRules (tests/test_native_source_selection.py compiles this block on its own)
// What the system Finder panel hands back (2026-12-24): every picked item must be a real path inside the allowed
// root, with no link on the way. One picked folder is used whole. Several folders and files become the folder
// they share (the source folder) and each item's path below it, so notes keep the same origin path as when that
// whole folder is picked later. Nothing is created, moved or deleted here.
enum SourceSelectionRules {
    static let maxItems = 2000
    static func standard(_ path:String) -> String { URL(fileURLWithPath:path).standardizedFileURL.path }
    static func problem(_ path:String, root:String) -> String? {
        let item=standard(path), base=standard(root)
        guard item.hasPrefix("/"), !item.contains("\0") else { return "고른 항목을 확인할 수 없어요." }
        guard item == base || item.hasPrefix(base + "/") else { return "홈 폴더 안에 있는 폴더와 파일만 고를 수 있어요." }
        var current=base
        for part in item.dropFirst(base.count).split(separator:"/") {
            current += "/" + part
            guard let type=(try? FileManager.default.attributesOfItem(atPath:current))?[.type] as? FileAttributeType else { return "고른 항목을 찾을 수 없어요." }
            if type == .typeSymbolicLink { return "바로가기(링크)는 고를 수 없어요. 원래 폴더나 파일을 골라 주세요." }
        }
        return nil
    }
    static func plan(_ paths:[String], root:String) -> (parent:String?, items:[String], error:String?) {
        var seen=Set<String>(), picked:[String]=[]
        for path in paths { let item=standard(path); if seen.insert(item).inserted { picked.append(item) } }
        guard !picked.isEmpty else { return (nil,[],"고른 항목이 없어요.") }
        guard picked.count <= maxItems else { return (nil,[],"한 번에 고를 수 있는 항목은 \(maxItems)개까지예요. 상위 폴더를 골라 주세요.") }
        for item in picked { if let problem=problem(item,root:root) { return (nil,[],problem) } }
        // Names the server refuses (hidden, a backslash, control characters) are refused here with a sentence.
        let base=standard(root)
        for item in picked {
            let below=item.dropFirst(base.count)
            if below.unicodeScalars.contains(where:{ $0.value < 32 || $0.value == 127 || $0 == "\\" }) || below.split(separator:"/").contains(where:{ $0.hasPrefix(".") }) {
                return (nil,[],"숨김 항목이나 이름에 \\ 같은 문자가 든 항목은 고를 수 없어요.")
            }
        }
        var isDirectory:ObjCBool=false
        if picked.count == 1, FileManager.default.fileExists(atPath:picked[0],isDirectory:&isDirectory), isDirectory.boolValue { return (picked[0],[],nil) }
        let containers=picked.map { URL(fileURLWithPath:$0).deletingLastPathComponent().standardizedFileURL.pathComponents }
        var shared=containers[0]
        for parts in containers.dropFirst() { var same=0; while same < shared.count, same < parts.count, shared[same] == parts[same] { same += 1 }; shared=Array(shared.prefix(same)) }
        let parent=NSString.path(withComponents:shared)
        guard parent == base || parent.hasPrefix(base + "/") else { return (nil,[],"홈 폴더 안에 있는 폴더와 파일만 고를 수 있어요.") }
        // Items from different places that only meet at the root itself would make the whole root the source folder.
        if parent == base, Set(containers.map { NSString.path(withComponents:$0) }).count > 1 { return (nil,[],"서로 다른 위치에 있는 항목은 한 번에 고를 수 없어요. 한 폴더 안에서 골라 주세요.") }
        return (parent,picked.map { String($0.dropFirst(parent.count + 1)) }.sorted(),nil)
    }
}
// END SourceSelectionRules

final class FolderSelector: NSObject, NSTableViewDataSource, NSTableViewDelegate, NSWindowDelegate {
    let panel: NSPanel
    let parent: NSWindow
    let root: String
    var current: String
    var children: [URL] = []
    let table = NSTableView()
    let pathLabel = NSTextField(wrappingLabelWithString: "")
    let chooseButton = NSButton(title:"이 폴더 고르기",target:nil,action:nil)
    let cancelButton = NSButton(title:"취소",target:nil,action:nil)
    let parentButton = NSButton(title:"상위 폴더",target:nil,action:nil)
    let newFolderButton = NSButton(title:"새 폴더",target:nil,action:nil)
    let completion: (String?) -> Void
    let record: (String,[String:Any]) -> Void
    var finished = false
    var navigationEpoch = 0
    var loading = false
    static let ioLock = NSLock()
    static var ioActive = false
    static let ioQueue = DispatchQueue(label:"local.omniforge.folder-reader",qos:.userInitiated)
    static func acquireIO() -> Bool { ioLock.lock(); defer { ioLock.unlock() }; if ioActive { return false }; ioActive=true; return true }
    static func releaseIO() { ioLock.lock(); ioActive=false; ioLock.unlock() }
    func controlsLoading(_ value:Bool) { loading=value;chooseButton.isEnabled = !value;table.isEnabled = !value;parentButton.isEnabled = !value && current != root;newFolderButton.isEnabled = !value }
    // keepOnFailure: a failed step (a new folder that could not be made) leaves the current list as it was.
    func beginIO(_ operation:@escaping()->(String?,[URL]?,String?),confirm:Bool=false,keepOnFailure:Bool=false,note:String?=nil) -> Bool {
        guard !finished, Self.acquireIO() else { chooseButton.isEnabled=false; pathLabel.stringValue="폴더 확인 작업이 아직 끝나지 않았습니다. 취소하거나 잠시 후 다시 시도하세요.";record("native-owned-folder-io-busy",["path_recorded":false]);return false }
        navigationEpoch += 1; let epoch=navigationEpoch;controlsLoading(true);pathLabel.stringValue=confirm ? "폴더를 최종 확인하고 있습니다… 취소할 수 있습니다." : "폴더 목록을 읽고 있습니다… 취소할 수 있습니다."
        record("native-owned-folder-loading",["confirm":confirm,"path_recorded":false])
        DispatchQueue.main.asyncAfter(deadline:.now()+10) { [weak self] in
            guard let self=self,!self.finished,self.navigationEpoch==epoch,self.loading else { return }
            self.navigationEpoch += 1;self.loading=false;self.chooseButton.isEnabled=false;self.table.isEnabled=false;self.parentButton.isEnabled=false;self.newFolderButton.isEnabled=false
            self.pathLabel.stringValue="폴더 응답이 오래 걸립니다. 취소 버튼으로 닫을 수 있습니다. 원본은 변경되지 않았습니다."
            self.record("native-owned-folder-io-timeout",["seconds":10,"path_recorded":false])
        }
        Self.ioQueue.async { [weak self] in
            let outcome=operation();Self.releaseIO()
            DispatchQueue.main.async { [weak self] in
                guard let self=self,!self.finished,self.navigationEpoch==epoch else { return }
                self.controlsLoading(false)
                if outcome.0 == nil && keepOnFailure { self.pathLabel.stringValue=self.current+"\n"+(outcome.2 ?? "새 폴더를 만들지 못했어요.");self.record("native-owned-folder-create-failed",["path_recorded":false]);return }
                guard let path=outcome.0 else { self.chooseButton.isEnabled=false;self.children=[];self.table.reloadData();self.table.deselectAll(nil);self.pathLabel.stringValue=outcome.2 ?? "폴더를 찾을 수 없거나 접근할 수 없습니다.";self.record("native-owned-folder-access-denied",["path_recorded":false]);return }
                if confirm { self.finish(path);return }
                self.current=path;self.children=outcome.1 ?? [];self.pathLabel.stringValue=note.map { path+"\n"+$0 } ?? path;self.table.reloadData();self.table.deselectAll(nil);self.parentButton.isEnabled=self.current != self.root
                self.record("native-owned-folder-directory",["path":path,"child_count":self.children.count])
            }
        }
        return true
    }
    init(root:String,parent:NSWindow,record:@escaping(String,[String:Any])->Void,completion:@escaping(String?)->Void) {
        self.root = URL(fileURLWithPath:root).standardizedFileURL.path
        self.current = self.root; self.parent = parent; self.record = record; self.completion = completion
        panel = NSPanel(contentRect:NSRect(x:0,y:0,width:680,height:490),styleMask:[.titled,.closable],backing:.buffered,defer:false)
        super.init()
        panel.title = "폴더 고르기"; panel.isReleasedWhenClosed = false; panel.delegate = self
        let view = panel.contentView!
        let heading = NSTextField(labelWithString:"폴더 고르기"); heading.font = .boldSystemFont(ofSize:22); heading.frame = NSRect(x:24,y:430,width:620,height:30); view.addSubview(heading)
        let hint = NSTextField(labelWithString:"하위 폴더는 두 번 눌러 열고, 지금 보이는 폴더를 고를 수 있어요. [새 폴더]로 이 안에 폴더를 만들 수 있어요."); hint.font = .systemFont(ofSize:13); hint.frame = NSRect(x:24,y:401,width:630,height:22); view.addSubview(hint)
        pathLabel.font = .monospacedSystemFont(ofSize:12,weight:.regular); pathLabel.frame = NSRect(x:24,y:340,width:630,height:55); view.addSubview(pathLabel)
        let column = NSTableColumn(identifier:NSUserInterfaceItemIdentifier("folder")); column.title = "하위 폴더"; column.width = 618; table.addTableColumn(column)
        table.dataSource = self; table.delegate = self; table.rowHeight = 30; table.usesAlternatingRowBackgroundColors = true; table.target = self; table.doubleAction = #selector(openSelected)
        let scroll = NSScrollView(frame:NSRect(x:24,y:112,width:632,height:218)); scroll.documentView = table; scroll.hasVerticalScroller = true; scroll.borderType = .bezelBorder; view.addSubview(scroll)
        let scope = NSTextField(wrappingLabelWithString:"고른 폴더의 원본은 보존돼요. 접근이 허용된 폴더만 열 수 있어요."); scope.font = .systemFont(ofSize:12); scope.textColor = .secondaryLabelColor; scope.frame = NSRect(x:24,y:62,width:632,height:42); view.addSubview(scope)
        parentButton.frame = NSRect(x:24,y:19,width:105,height:32); parentButton.bezelStyle = .rounded; parentButton.target = self; parentButton.action = #selector(goParent); view.addSubview(parentButton)
        newFolderButton.frame = NSRect(x:135,y:19,width:105,height:32); newFolderButton.bezelStyle = .rounded; newFolderButton.target = self; newFolderButton.action = #selector(newFolder); view.addSubview(newFolderButton)
        cancelButton.frame = NSRect(x:416,y:19,width:100,height:32); cancelButton.bezelStyle = .rounded; cancelButton.target = self; cancelButton.action = #selector(cancel); cancelButton.keyEquivalent = "\u{1b}"; view.addSubview(cancelButton)
        chooseButton.frame = NSRect(x:523,y:19,width:133,height:32); chooseButton.bezelStyle = .rounded; chooseButton.target = self; chooseButton.action = #selector(choose); chooseButton.keyEquivalent = "\r"; view.addSubview(chooseButton)
        panel.defaultButtonCell = chooseButton.cell as? NSButtonCell
        chooseButton.isEnabled=false
    }
    func show() { if navigationEpoch == 0 { _ = navigate(root) }; panel.setFrameOrigin(NSPoint(x:parent.frame.midX-panel.frame.width/2,y:parent.frame.midY-panel.frame.height/2)); parent.addChildWindow(panel,ordered:.above); panel.makeKeyAndOrderFront(nil); record("native-owned-folder-panel-visible",["window_number":panel.windowNumber,"visible":panel.isVisible,"root":root,"mode":"owned child window; parent close remains enabled"]) }
    // fallback: where to open instead when `path` cannot be opened (used for the starting folder only).
    func navigate(_ path:String,fallback:String?=nil) -> Bool {
        let allowedRoot=root
        func list(_ path:String) -> (String?,[URL]?,String?) {
            let raw=URL(fileURLWithPath:path).standardizedFileURL,resolved=raw.resolvingSymlinksInPath()
            guard raw.path==resolved.path,resolved.path==allowedRoot || resolved.path.hasPrefix(allowedRoot+"/"),let values=try? resolved.resourceValues(forKeys:[.isDirectoryKey,.isSymbolicLinkKey]),values.isDirectory==true,values.isSymbolicLink != true else { return (nil,nil,"폴더를 찾을 수 없거나 접근할 수 없습니다.") }
            do {
                let urls=try FileManager.default.contentsOfDirectory(at:resolved,includingPropertiesForKeys:[.isDirectoryKey,.isSymbolicLinkKey],options:[.skipsHiddenFiles])
                let children=urls.filter { url in guard let v=try? url.resourceValues(forKeys:[.isDirectoryKey,.isSymbolicLinkKey]) else { return false };return v.isDirectory==true && v.isSymbolicLink != true && url.standardizedFileURL.path==url.resolvingSymlinksInPath().path }.sorted{$0.lastPathComponent.localizedStandardCompare($1.lastPathComponent) == .orderedAscending}
                return (resolved.path,children,nil)
            } catch { return (nil,nil,"폴더 접근이 허용되지 않았습니다.") }
        }
        return beginIO {
            let first=list(path)
            if first.0 == nil, let fallback=fallback { return list(fallback) }
            return first
        }
    }
    func numberOfRows(in tableView:NSTableView) -> Int { children.count }
    func tableView(_ tableView:NSTableView,viewFor tableColumn:NSTableColumn?,row:Int) -> NSView? { let field = NSTextField(labelWithString:"📁  " + children[row].lastPathComponent); field.font = .systemFont(ofSize:14); return field }
    @objc func openSelected() { guard table.selectedRow >= 0, table.selectedRow < children.count else { return }; _ = navigate(children[table.selectedRow].path) }
    @objc func goParent() { guard current != root else { return }; _ = navigate(URL(fileURLWithPath:current).deletingLastPathComponent().path) }
    @objc func choose(_ sender:Any?) {
        guard chooseButton.isEnabled,!loading else { return };let path=current,allowedRoot=root
        _ = beginIO({
            let raw=URL(fileURLWithPath:path).standardizedFileURL
            guard raw.path==raw.resolvingSymlinksInPath().path,raw.path==allowedRoot || raw.path.hasPrefix(allowedRoot+"/"),let values=try? raw.resourceValues(forKeys:[.isDirectoryKey,.isSymbolicLinkKey]),values.isDirectory==true,values.isSymbolicLink != true else { return (nil,nil,"선택한 폴더가 바뀌었거나 접근할 수 없습니다.") }
            return (path,nil,nil)
        },confirm:true)
    }
    // [새 폴더]: a name, then the folder is made inside the one on screen and opened, ready for [이 폴더 고르기].
    @objc func newFolder(_ sender:Any?) {
        guard !loading,!finished,panel.attachedSheet == nil else { return }
        let alert=NSAlert(),field=NSTextField(frame:NSRect(x:0,y:0,width:320,height:24))
        alert.messageText="새 폴더 만들기"; alert.informativeText="지금 보고 있는 폴더 안에 만들어요.\n"+current
        field.stringValue="새 폴더"; alert.accessoryView=field
        alert.addButton(withTitle:"만들기"); alert.addButton(withTitle:"취소"); alert.window.initialFirstResponder=field
        record("native-owned-folder-create-open",["path_recorded":false])
        alert.beginSheetModal(for:panel) { [weak self] response in
            guard let self=self,response == .alertFirstButtonReturn,!self.finished else { return }
            self.createFolder(named:field.stringValue)
        }
    }
    func createFolder(named name:String) {
        if let problem=NewFolderRules.nameError(name) { pathLabel.stringValue=current+"\n"+problem; return }
        let parentPath=current,allowedRoot=root
        _ = beginIO({
            let made=NewFolderRules.create(name:name,in:parentPath,root:allowedRoot)
            guard let path=made.path else { return (nil,nil,made.error) }
            return (path,[],nil)
        },keepOnFailure:true,note:"새 폴더를 만들었어요. [이 폴더 고르기]를 누르면 이 폴더를 써요.")
    }
    @objc func cancel(_ sender:Any?) { finish(nil) }
    func windowShouldClose(_ sender:NSWindow) -> Bool { cancel(nil); return false }
    func finish(_ value:String?) { guard !finished else { return }; finished = true; navigationEpoch += 1; loading=false; panel.attachedSheet.map { panel.endSheet($0) }; parent.removeChildWindow(panel); panel.orderOut(nil); record("native-owned-folder-action",["accepted":value != nil,"path":value ?? "", "control":"actual own AppKit NSButton action"]); completion(value) }
}

final class XlsxSelector: NSObject, NSTableViewDataSource, NSTableViewDelegate, NSWindowDelegate {
    let panel: NSPanel
    let parent: NSWindow
    let root: String
    var current: String
    var children: [URL] = []
    let table = NSTableView()
    let pathLabel = NSTextField(wrappingLabelWithString: "")
    let chooseButton = NSButton(title:"열기",target:nil,action:nil)
    let cancelButton = NSButton(title:"취소",target:nil,action:nil)
    let parentButton = NSButton(title:"상위 폴더",target:nil,action:nil)
    let completion: (URL?) -> Void
    let record: (String,[String:Any]) -> Void
    var finished = false
    init(root:String,parent:NSWindow,record:@escaping(String,[String:Any])->Void,completion:@escaping(URL?)->Void) {
        self.root = URL(fileURLWithPath:root).standardizedFileURL.resolvingSymlinksInPath().path
        current = self.root; self.parent = parent; self.record = record; self.completion = completion
        panel = NSPanel(contentRect:NSRect(x:0,y:0,width:680,height:490),styleMask:[.titled,.closable],backing:.buffered,defer:false)
        super.init(); panel.title = "엑셀 이름 명단 선택"; panel.isReleasedWhenClosed = false; panel.delegate = self
        let view = panel.contentView!
        let heading = NSTextField(labelWithString:"엑셀 이름 명단 선택"); heading.font = .boldSystemFont(ofSize:22); heading.frame = NSRect(x:24,y:430,width:620,height:30); view.addSubview(heading)
        let hint = NSTextField(labelWithString:"이름 열이 있는 엑셀 파일을 선택하세요."); hint.font = .systemFont(ofSize:13); hint.frame = NSRect(x:24,y:401,width:630,height:22); view.addSubview(hint)
        pathLabel.font = .monospacedSystemFont(ofSize:12,weight:.regular); pathLabel.frame = NSRect(x:24,y:340,width:630,height:55); view.addSubview(pathLabel)
        let column = NSTableColumn(identifier:NSUserInterfaceItemIdentifier("xlsx")); column.title = "폴더·엑셀 파일"; column.width = 618; table.addTableColumn(column)
        table.dataSource = self; table.delegate = self; table.rowHeight = 30; table.usesAlternatingRowBackgroundColors = true; table.allowsMultipleSelection = false; table.target = self; table.doubleAction = #selector(openSelected)
        let scroll = NSScrollView(frame:NSRect(x:24,y:112,width:632,height:218)); scroll.documentView = table; scroll.hasVerticalScroller = true; scroll.borderType = .bezelBorder; view.addSubview(scroll)
        let scope = NSTextField(wrappingLabelWithString:"폴더는 두 번 눌러 이동하고, 엑셀 파일 하나를 선택한 뒤 열기를 누르세요."); scope.font = .systemFont(ofSize:12); scope.textColor = .secondaryLabelColor; scope.frame = NSRect(x:24,y:62,width:632,height:42); view.addSubview(scope)
        parentButton.frame = NSRect(x:24,y:19,width:105,height:32); parentButton.bezelStyle = .rounded; parentButton.target = self; parentButton.action = #selector(goParent); view.addSubview(parentButton)
        cancelButton.frame = NSRect(x:416,y:19,width:100,height:32); cancelButton.bezelStyle = .rounded; cancelButton.target = self; cancelButton.action = #selector(cancel); cancelButton.keyEquivalent = "\u{1b}"; view.addSubview(cancelButton)
        chooseButton.frame = NSRect(x:523,y:19,width:133,height:32); chooseButton.bezelStyle = .rounded; chooseButton.target = self; chooseButton.action = #selector(choose); chooseButton.keyEquivalent = "\r"; view.addSubview(chooseButton)
        panel.defaultButtonCell = chooseButton.cell as? NSButtonCell; _ = navigate(self.root)
    }
    func inScope(_ url:URL) -> Bool { let raw=url.standardizedFileURL; return raw.path == raw.resolvingSymlinksInPath().path && (raw.path == root || raw.path.hasPrefix(root + "/")) }
    func readableFile(_ url:URL) -> Bool {
        guard inScope(url), url.pathExtension.lowercased() == "xlsx", FileManager.default.isReadableFile(atPath:url.path), let v=try? url.resourceValues(forKeys:[.isRegularFileKey,.isSymbolicLinkKey,.isAliasFileKey]),v.isRegularFile == true,v.isSymbolicLink != true,v.isAliasFile != true else { return false }; return true
    }
    var selectedURL:URL? { guard table.selectedRow >= 0,table.selectedRow < children.count else { return nil };let url=children[table.selectedRow];return readableFile(url) ? url : nil }
    func show() { panel.setFrameOrigin(NSPoint(x:parent.frame.midX-panel.frame.width/2,y:parent.frame.midY-panel.frame.height/2));parent.addChildWindow(panel,ordered:.above);panel.makeKeyAndOrderFront(nil);record("native-owned-xlsx-visible",["visible":panel.isVisible,"window_number":panel.windowNumber,"path_recorded":false]) }
    func navigate(_ path:String) -> Bool {
        let url=URL(fileURLWithPath:path).standardizedFileURL
        guard inScope(url),let v=try? url.resourceValues(forKeys:[.isDirectoryKey,.isSymbolicLinkKey,.isAliasFileKey]),v.isDirectory == true,v.isSymbolicLink != true,v.isAliasFile != true else { children=[];table.reloadData();table.deselectAll(nil);chooseButton.isEnabled=false;pathLabel.stringValue="폴더를 찾을 수 없거나 접근할 수 없습니다.";record("native-owned-xlsx-navigation-blocked",["path_recorded":false]);return false }
        let urls:[URL]
        do { urls=try FileManager.default.contentsOfDirectory(at:url,includingPropertiesForKeys:[.isDirectoryKey,.isRegularFileKey,.isSymbolicLinkKey,.isAliasFileKey],options:[.skipsHiddenFiles]) }
        catch { children=[];table.reloadData();table.deselectAll(nil);chooseButton.isEnabled=false;pathLabel.stringValue="폴더 접근이 허용되지 않았습니다.";record("native-owned-xlsx-access-denied",["path_recorded":false]);return false }
        current=url.path;children=urls.filter { child in guard self.inScope(child),let values=try? child.resourceValues(forKeys:[.isDirectoryKey,.isSymbolicLinkKey,.isAliasFileKey]),values.isSymbolicLink != true,values.isAliasFile != true else { return false };return values.isDirectory == true || self.readableFile(child) }.sorted { a,b in let ad=(try? a.resourceValues(forKeys:[.isDirectoryKey]))?.isDirectory == true,bd=(try? b.resourceValues(forKeys:[.isDirectoryKey]))?.isDirectory == true;return ad != bd ? ad : a.lastPathComponent.localizedStandardCompare(b.lastPathComponent) == .orderedAscending }
        pathLabel.stringValue=current;table.reloadData();table.deselectAll(nil);chooseButton.isEnabled=false;parentButton.isEnabled=current != root;record("native-owned-xlsx-directory",["child_count":children.count,"path_recorded":false]);return true
    }
    func selectFixture(_ url:URL) -> Bool { guard readableFile(url),navigate(url.deletingLastPathComponent().path),let row=children.firstIndex(where:{$0.standardizedFileURL.path == url.standardizedFileURL.path}) else { return false };table.selectRowIndexes(IndexSet(integer:row),byExtendingSelection:false);table.scrollRowToVisible(row);chooseButton.isEnabled=selectedURL != nil;record("native-owned-xlsx-row-selected",["actual_table_row":true,"selected_count":table.numberOfSelectedRows,"path_recorded":false]);return selectedURL != nil }
    func numberOfRows(in tableView:NSTableView) -> Int { children.count }
    func tableView(_ tableView:NSTableView,viewFor tableColumn:NSTableColumn?,row:Int) -> NSView? { let url=children[row],isDirectory=(try? url.resourceValues(forKeys:[.isDirectoryKey]))?.isDirectory == true;let field=NSTextField(labelWithString:(isDirectory ? "📁  " : "▤  ")+url.lastPathComponent);field.font = .systemFont(ofSize:14);return field }
    func tableViewSelectionDidChange(_ notification:Notification) { chooseButton.isEnabled=selectedURL != nil }
    @objc func openSelected() { guard table.selectedRow >= 0,table.selectedRow < children.count else { return };let url=children[table.selectedRow];if (try? url.resourceValues(forKeys:[.isDirectoryKey]))?.isDirectory == true { _=navigate(url.path) } else { choose(nil) } }
    @objc func goParent() { guard current != root else { return };_=navigate(URL(fileURLWithPath:current).deletingLastPathComponent().path) }
    @objc func choose(_ sender:Any?) { guard chooseButton.isEnabled,let url=selectedURL else { record("native-owned-xlsx-confirm-blocked",["path_recorded":false]);return };finish(url) }
    @objc func cancel(_ sender:Any?) { finish(nil) }
    func windowShouldClose(_ sender:NSWindow) -> Bool { cancel(nil);return false }
    func finish(_ url:URL?) { guard !finished else { return };finished=true;parent.removeChildWindow(panel);panel.orderOut(nil);record("native-owned-xlsx-action",["accepted":url != nil,"actual_button":true,"path_recorded":false]);completion(url) }
}

final class FolderDropWebView: WKWebView {
    weak var folderDropOwner: AppDelegate?
    override func draggingEntered(_ sender: NSDraggingInfo) -> NSDragOperation { folderDropOwner?.folderDrag(sender) ?? [] }
    override func draggingUpdated(_ sender: NSDraggingInfo) -> NSDragOperation { folderDropOwner?.folderDrag(sender) ?? [] }
    override func draggingExited(_ sender: NSDraggingInfo?) { folderDropOwner?.endFolderDrag() }
    override func wantsPeriodicDraggingUpdates() -> Bool { true }
    override func prepareForDragOperation(_ sender: NSDraggingInfo) -> Bool { folderDropOwner?.folderDropReady(sender) ?? false }
    override func performDragOperation(_ sender: NSDraggingInfo) -> Bool { folderDropOwner?.performFolderDrop(sender) ?? false }
}

final class FolderDragContext {
    let sequence: Int
    let path: String
    let token = UUID().uuidString
    var tab = ""
    var epoch = -1
    var ready = false
    var point: [Double]? = nil       // where the folder was let go, in page coordinates (CSS px, origin top-left)
    var hover: [Double]? = nil       // the last pointer position told to the page while dragging
    var file: String? = nil
    init(sequence: Int, path: String) { self.sequence = sequence; self.path = path }
}

final class AppDelegate: NSObject, NSApplicationDelegate, WKNavigationDelegate, WKScriptMessageHandler, WKDownloadDelegate, NSWindowDelegate, WKUIDelegate, NSOpenSavePanelDelegate {
    var window: NSWindow!
    var web: WKWebView!
    var status: NSStatusItem!
    var backend: Process?
    var timer: Timer?
    var config: NativeConfig?
    var lockFD: Int32 = -1
    var pollInFlight = false
    var connected = false
    var busy = false
    var shutdownInProgress = false
    var quitStatusInFlight = false
    var quitStatusBlockedAlert = false
    var backendLog: FileHandle?
    var downloadPaths: [ObjectIdentifier: URL] = [:]
    var lastStatus: [String: Any] = [:]
    var controlTimer: Timer?
    var lastCommandID = ""
    // Diagnostic-only clipboard snapshot stays in memory and is never logged.
    var diagnosticClipboard: [[NSPasteboard.PasteboardType: Data]]?
    var diagnosticClipboardCount: Int?
    func restoreDiagnosticClipboard() -> Bool {
        guard let saved = diagnosticClipboard else { return false }
        let board = NSPasteboard.general
        guard board.changeCount == diagnosticClipboardCount else { diagnosticClipboard = nil; return false }
        let items = saved.map { values -> NSPasteboardItem in
            let item = NSPasteboardItem(); for (type, data) in values { item.setData(data, forType: type) }; return item
        }
        board.clearContents()
        let written = items.isEmpty || board.writeObjects(items)
        let restored = (board.pasteboardItems ?? []).map { item -> [NSPasteboard.PasteboardType:Data] in
            var values = [NSPasteboard.PasteboardType:Data](); for type in item.types { if let data = item.data(forType:type) { values[type] = data } }; return values
        }
        diagnosticClipboard = nil; diagnosticClipboardCount = nil; return written && restored == saved
    }
    func applicationWillTerminate(_ notification: Notification) { _ = restoreDiagnosticClipboard() }
    var uploadPanel: NSPanel?
    var uploadSelector: XlsxSelector?
    var uploadCompletion: (([URL]?) -> Void)?
    var uploadDiagnosticURL: URL?
    var folderPanel: NSOpenPanel?
    var folderPanelRoot = ""
    var folderSelector: FolderSelector?
    var activeQuitAlert: NSAlert?
    var folderDragContext: FolderDragContext?
    var folderDragSequence: Int?
    var offlinePolicyReady = false
    var portableSetupProcess: Process?
    var portableSetupError: String?
    var portablePrepared = false
    var portableValidationInFlight = false
    var configurationError: String?
    let launchClock = ProcessInfo.processInfo.systemUptime
    let owner = UUID().uuidString.lowercased()
    let args = CommandLine.arguments
    var evidence: URL? {
        if let i = args.firstIndex(of: "--evidence"), i + 1 < args.count { return URL(fileURLWithPath: args[i+1], isDirectory: true) }
        return config.map { URL(fileURLWithPath: $0.evidence_root, isDirectory: true) }
    }
    func record(_ event: String, _ fields: [String: Any] = [:]) {
        guard let dir = evidence else { return }
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        var data = fields
        data["elapsed_ms"] = Int((ProcessInfo.processInfo.systemUptime - launchClock) * 1000)
        data["event"] = event; data["time"] = ISO8601DateFormatter().string(from: Date())
        data["app_pid"] = ProcessInfo.processInfo.processIdentifier; if data["pid"] == nil { data["pid"] = ProcessInfo.processInfo.processIdentifier }; data["native_owner"] = owner
        if let window = window { data["windowNumber"] = window.windowNumber; data["visible"] = window.isVisible }
        let destination = dir.appendingPathComponent("NATIVE-EVENTS.jsonl")
        guard var bytes = try? JSONSerialization.data(withJSONObject: data, options: [.sortedKeys]) else { return }
        bytes.append(10)
        if !FileManager.default.fileExists(atPath: destination.path) { _ = FileManager.default.createFile(atPath: destination.path, contents: nil) }
        if let h = try? FileHandle(forWritingTo: destination) { _ = try? h.seekToEnd(); try? h.write(contentsOf: bytes); try? h.close() }
    }
    func preparationHTML(_ message: String, retryPortable: Bool = false) {
        let text = message.replacingOccurrences(of: "&", with: "&amp;").replacingOccurrences(of: "<", with: "&lt;")
        let retry = retryPortable ? "<p><button onclick=\"window.webkit.messageHandlers.omniforgeNative.postMessage({action:'retryPortableSetup'})\" style=\"font:inherit;padding:10px 18px;border-radius:10px;border:1px solid #c8cfdb;background:#ebf0fa\">다시 확인</button></p>" : ""
        web.loadHTMLString("""
        <!doctype html><html lang="ko"><meta charset="utf-8"><style>body{font:18px -apple-system;padding:55px;background:#f6f5f2;color:#222}main{background:white;padding:36px;border-radius:16px}h1{font-size:32px}.state{background:#ebf0fa;padding:20px;border-radius:10px;white-space:pre-wrap}</style><main><h1>OmniForge</h1><p>오프라인 문서 변환 전용 맥 창</p><div class="state">\(text)</div>\(retry)<p>창을 닫아도 앱은 계속 실행됩니다. 메뉴 막대에서 이 창을 다시 열 수 있습니다.</p><p>이미 완료한 문서와 같은 조건의 기존 실패는 자동 변환하지 않습니다.</p></main></html>
        """, baseURL: nil)
    }
    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.setActivationPolicy(.regular)
        if !args.contains("--self-test") || args.contains("--config") {
            let url: URL
            if let i = args.firstIndex(of: "--config"), i+1 < args.count { url = URL(fileURLWithPath: args[i+1]) }
            else { url = Bundle.main.resourceURL!.appendingPathComponent("native-config.json") }
            do {
                let decoded=try JSONDecoder().decode(NativeConfig.self, from:Data(contentsOf:url))
                config=try decoded.resolved(resources:Bundle.main.resourceURL!,home:NSHomeDirectory())
                if config?.portable == true && !args.contains("--self-test") { try createPortableDirectories() }
            } catch {
                configurationError=(error as? PortableConfigError)?.code ?? "PORTABLE_CONFIG_PATH_INVALID"
                config=nil
            }
        }
        setupMenu()
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1100, height: 760), styleMask: [.titled, .closable, .miniaturizable, .resizable], backing: .buffered, defer: false)
        window.contentMinSize = NSSize(width: 900, height: 700)
        window.title = "OmniForge — 오프라인 문서 변환"; window.isReleasedWhenClosed = false; window.delegate = self; window.center()
        let controller = WKUserContentController()
        controller.add(self, name: "omniforgeNative")
        let bridge = """
        (()=>{const pending=new Map();let counter=0;window.omniforgeNative={chooseFolder:(inputId,startPath)=>new Promise(resolve=>{const id=String(++counter);pending.set(id,resolve);window.webkit.messageHandlers.omniforgeNative.postMessage({action:'chooseFolder',id,inputId,startPath:typeof startPath==='string'?startPath:''});}),chooseSources:startPath=>new Promise(resolve=>{const id=String(++counter);pending.set(id,resolve);window.webkit.messageHandlers.omniforgeNative.postMessage({action:'chooseSources',id,startPath:typeof startPath==='string'?startPath:''});})};window.__omniforgeNativeSourcesPicked=(id,result)=>{const resolve=pending.get(id);if(resolve){pending.delete(id);resolve(result&&typeof result==='object'?result:{parent:'',items:[]});}};window.__omniforgeNativeFolderPicked=(id,inputId,path)=>{const input=document.getElementById(inputId);if(input&&path){input.value=path;input.dispatchEvent(new Event('input',{bubbles:true}));input.dispatchEvent(new Event('change',{bubbles:true}));}const resolve=pending.get(id);if(resolve){pending.delete(id);resolve({path});}};})();
        """
        controller.addUserScript(WKUserScript(source: bridge, injectionTime: .atDocumentStart, forMainFrameOnly: true))
        let webConfig = WKWebViewConfiguration(); webConfig.userContentController = controller
        let rules = "[{\"trigger\":{\"url-filter\":\"^https?://\",\"unless-domain\":[\"127.0.0.1\"]},\"action\":{\"type\":\"block\"}}]"
        if config != nil || args.contains("--self-test") {
            let ruleRoot:URL
            if args.contains("--self-test"), let dir=evidence { ruleRoot=dir.deletingLastPathComponent().deletingLastPathComponent() }
            else if let c=config, c.portable { ruleRoot=URL(fileURLWithPath:c.state_project_root) }
            else { ruleRoot=config.map { URL(fileURLWithPath:$0.state_root).deletingLastPathComponent() } ?? evidence.map { $0.deletingLastPathComponent().deletingLastPathComponent() } ?? Bundle.main.bundleURL.deletingLastPathComponent().deletingLastPathComponent() }
            let ruleURL = ruleRoot.appendingPathComponent("build/native-webkit-rules",isDirectory:true)
            try? FileManager.default.createDirectory(at:ruleURL,withIntermediateDirectories:true)
            WKContentRuleListStore(url:ruleURL).compileContentRuleList(forIdentifier: "OmniForgeLocalOnly", encodedContentRuleList: rules) { list, error in if let list = list { controller.add(list); self.offlinePolicyReady = true }; self.record("offline-web-policy", ["compiled": list != nil, "error": error?.localizedDescription ?? ""]) }
        }
        webConfig.websiteDataStore = .nonPersistent()
        let dropView = FolderDropWebView(frame: window.contentView!.bounds, configuration: webConfig)
        dropView.folderDropOwner = self
        dropView.registerForDraggedTypes([.fileURL])
        web = dropView
        web.autoresizingMask = [.width, .height]; web.navigationDelegate = self; web.uiDelegate = self
        window.contentView?.addSubview(web)
        preparationHTML(configurationError.map(portableErrorMessage) ?? (config?.portable == true ? "앱에 포함된 변환 엔진을 확인하고 있습니다. 인터넷 연결이나 별도 설치는 필요하지 않습니다." : args.contains("--self-test") ? "전용 창·메뉴 막대 준비 확인 중\n이 준비 화면은 실제 문서 변환 결과가 아닙니다." : "문서 상태를 읽는 중입니다. 저장된 작업은 이어하기 전까지 변환하지 않습니다."))
        reopen(); record("launch", ["mode": args.contains("--self-test") ? "native-preparation" : "native-product", "backendStarted": false])
        if !args.contains("--self-test") && configurationError == nil { if config?.portable == true { beginPortableSetup() } else { startBackend() } }
        setupControl()
    }
    func setupMenu() {
        let menu = NSMenu(); let appItem = NSMenuItem(); let appMenu = NSMenu(title: "OmniForge")
        let reopenItem = NSMenuItem(title: "OmniForge 창 열기", action: #selector(reopen), keyEquivalent: "1"); reopenItem.target = self; appMenu.addItem(reopenItem)
        appMenu.addItem(.separator())
        let quitItem = NSMenuItem(title: "OmniForge 종료", action: #selector(quit), keyEquivalent: "q"); quitItem.target = self; appMenu.addItem(quitItem)
        appItem.submenu = appMenu; menu.addItem(appItem)
        // Nil targets route standard editing actions to the focused native/WebKit responder.
        let editItem = NSMenuItem(); let editMenu = NSMenu(title: "편집")
        for (title, action, key, shifted) in [
            ("실행 취소", "undo:", "z", false), ("다시 실행", "redo:", "z", true),
            ("오려두기", "cut:", "x", false), ("복사", "copy:", "c", false),
            ("붙여넣기", "paste:", "v", false), ("전체 선택", "selectAll:", "a", false)
        ] {
            if action == "cut:" || action == "selectAll:" { editMenu.addItem(.separator()) }
            let item = NSMenuItem(title: title, action: NSSelectorFromString(action), keyEquivalent: key)
            item.keyEquivalentModifierMask = shifted ? [.command, .shift] : [.command]
            editMenu.addItem(item)
        }
        editItem.submenu = editMenu; menu.addItem(editItem); NSApp.mainMenu = menu
        status = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength); status.button?.title = "OmniForge · 준비"
        let statusMenu = NSMenu(title: "OmniForge")
        let statusReopen = NSMenuItem(title: "창 다시 열기", action: #selector(reopen), keyEquivalent: ""); statusReopen.target = self; statusMenu.addItem(statusReopen)
        statusMenu.addItem(.separator())
        let summary = NSMenuItem(title: "작업 상태 확인 중", action: nil, keyEquivalent: ""); summary.isEnabled = false; statusMenu.addItem(summary)
        let statusQuit = NSMenuItem(title: "OmniForge 종료", action: #selector(quit), keyEquivalent: ""); statusQuit.target = self; statusMenu.addItem(statusQuit)
        status.menu = statusMenu
    }
    func canonical(_ path: String) -> String { URL(fileURLWithPath: path).standardizedFileURL.resolvingSymlinksInPath().path }
    func createPortableDirectories() throws {
        guard let c=config,c.portable else { return }
        if c.preservedState {
            // Existing data remains in place. Preparation alone gets the normal
            // Application Support directory; never fabricate a missing legacy state.
            for path in [c.state_project_root,c.state_root,c.synthetic_input_root,c.evidence_root,c.downloads_root,c.output_root,c.lock_path] { try NativeConfig.validateDirectoryPath(path) }
            for path in [c.state_project_root,c.state_root,c.synthetic_input_root] {
                var directory:ObjCBool=false
                guard FileManager.default.fileExists(atPath:path,isDirectory:&directory),directory.boolValue else { throw PortableConfigError("PORTABLE_PRESERVED_STATE_MISSING") }
            }
            for path in [c.preparationRoot,c.preparationRoot+"/logs"] {
                try NativeConfig.validateDirectoryPath(path)
                do { try FileManager.default.createDirectory(atPath:path,withIntermediateDirectories:true,attributes:[.posixPermissions:0o700]) }
                catch { throw PortableConfigError("PORTABLE_DATA_DIRECTORY_UNAVAILABLE") }
                try NativeConfig.validateDirectoryPath(path)
            }
            return
        }
        for path in [c.state_project_root,c.state_root,c.synthetic_input_root,c.evidence_root,c.downloads_root,c.output_root] {
            try NativeConfig.validateDirectoryPath(path)
            do { try FileManager.default.createDirectory(atPath:path,withIntermediateDirectories:true,attributes:[.posixPermissions:0o700]) }
            catch { throw PortableConfigError("PORTABLE_DATA_DIRECTORY_UNAVAILABLE") }
            try NativeConfig.validateDirectoryPath(path)
        }
        try NativeConfig.validateDirectoryPath(c.lock_path)
    }
    func ownedLock(_ c:NativeConfig) -> Bool {
        if lockFD >= 0 { return true }
        lockFD = Darwin.open(c.lock_path, O_CREAT | O_RDWR | (c.portable ? O_NOFOLLOW : 0), mode_t(0o600))
        guard lockFD >= 0, flock(lockFD, LOCK_EX | LOCK_NB) == 0 else {
            if lockFD >= 0 { _=Darwin.close(lockFD);lockFD = -1 }
            preparationHTML("이 후보의 OmniForge 앱이 이미 실행 중이거나 실행 잠금을 확인할 수 없습니다. 중복 작업을 시작하지 않았습니다.")
            record("duplicate-app-blocked");DispatchQueue.main.asyncAfter(deadline:.now()+1) { self.quit() };return false
        }
        return true
    }
    func portableEnvironment() -> [String:String] {
        var env=ProcessInfo.processInfo.environment
        env.removeValue(forKey:"PYTHONPATH");env.removeValue(forKey:"PYTHONHOME")
        env["HOME"]=NSHomeDirectory();env["PYTHONDONTWRITEBYTECODE"]="1"
        env["PATH"]="/usr/bin:/bin"
        return env
    }
    func showPortableFailure(_ code:String, message:String? = nil) {
        portableSetupError=code;status.button?.title="OmniForge · 준비 실패"
        let supplied=message.flatMap { text -> String? in
            guard !text.isEmpty,text.count<=600,!text.contains("/Users/"),!text.contains("/Library/"),text.range(of:"[가-힣]",options:.regularExpression) != nil else { return nil };return text
        }
        preparationHTML((supplied ?? portableErrorMessage(code))+"\n확인 코드: "+code,retryPortable:true)
        record("portable-setup-failed",["error":code,"automatic_conversion":false,"download_calls":0])
    }
    func beginPortableSetup() {
        guard let c=config,c.portable,!connected,!shutdownInProgress,!portableValidationInFlight,portableSetupProcess==nil,backend?.isRunning != true else { return }
        do { try createPortableDirectories() } catch { showPortableFailure((error as? PortableConfigError)?.code ?? "PORTABLE_DATA_DIRECTORY_UNAVAILABLE");return }
        guard ownedLock(c) else { return }
        portableSetupError=nil;portablePrepared=false;status.button?.title="OmniForge · 준비"
        preparationHTML("앱에 포함된 변환 엔진을 확인하고 있습니다. 인터넷 연결이나 별도 설치는 필요하지 않습니다.")
        portableValidationInFlight=true
        record("portable-payload-verification-start")
        let resources=Bundle.main.resourceURL!
        DispatchQueue.global().async {
            let failure:String?
            do { _=try PortablePayloadVerifier.verify(c,resources:resources);failure=nil }
            catch { failure=(error as? PortableConfigError)?.code ?? "PORTABLE_PAYLOAD_CHANGED" }
            DispatchQueue.main.async {
                self.portableValidationInFlight=false
                guard !self.shutdownInProgress else { return }
                if let failure=failure { self.showPortableFailure(failure);return }
                self.record("portable-payload-verified-before-child",["child_started":false,"download_calls":0])
                self.launchPortablePreparation(c)
            }
        }
    }
    func launchPortablePreparation(_ c:NativeConfig) {
        guard !shutdownInProgress,portableSetupProcess==nil else { return }
        let process=Process(),pipe=Pipe()
        process.executableURL=URL(fileURLWithPath:c.python);process.currentDirectoryURL=URL(fileURLWithPath:c.candidate_root)
        // The manifest pin just verified above lets the direct child skip a repeat hash walk (portable.native_verified).
        process.arguments=["-I","-B",c.candidate_root+"/run_omniforge.py","portable-prepare","--state-project-root",c.preservedState ? c.preparationRoot : c.state_project_root,"--native-verified-manifest",c.portable_manifest_sha256 ?? ""]
        process.environment=portableEnvironment();process.standardInput=FileHandle.nullDevice;process.standardOutput=pipe
        let log=URL(fileURLWithPath:c.preservedState ? c.preparationRoot : c.evidence_root).appendingPathComponent("NATIVE-PORTABLE-PREPARE.log")
        if !FileManager.default.fileExists(atPath:log.path) { _=FileManager.default.createFile(atPath:log.path,contents:nil,attributes:[.posixPermissions:0o600]) }
        let errorLog=try? FileHandle(forWritingTo:log);_=try? errorLog?.seekToEnd();process.standardError=errorLog ?? FileHandle.nullDevice
        do { try process.run();portableSetupProcess=process;record("portable-setup-start",["setup_pid":process.processIdentifier,"offline_payload_only":true,"download_calls":0]) }
        catch { try? errorLog?.close();showPortableFailure("PORTABLE_SETUP_START_FAILED");return }
        DispatchQueue.global().async {
            var output=Data(),oversized=false
            while true {
                let chunk=pipe.fileHandleForReading.availableData
                if chunk.isEmpty { break }
                if output.count+chunk.count<=65536 { output.append(chunk) } else { oversized=true }
            }
            process.waitUntilExit();try? errorLog?.close();try? pipe.fileHandleForReading.close()
            let result = !oversized ? (try? JSONSerialization.jsonObject(with:output)) as? [String:Any] : nil
            DispatchQueue.main.async {
                guard self.portableSetupProcess === process else { return }
                self.portableSetupProcess=nil
                if self.shutdownInProgress { return }
                guard process.terminationStatus==0,process.terminationReason == .exit,result?["schema"] as? String == "omniforge.portable-ready.v1",result?["ready"] as? Bool == true else {
                    let raw=result?["error"] as? String ?? result?["code"] as? String ?? "PORTABLE_SETUP_OUTPUT_INVALID"
                    let code=raw.range(of:"^[A-Z][A-Z0-9_]{0,119}$",options:.regularExpression) != nil ? raw : "PORTABLE_SETUP_OUTPUT_INVALID"
                    self.showPortableFailure(code,message:result?["message"] as? String);return
                }
                self.portablePrepared=true;self.record("portable-setup-ready",["schema":"omniforge.portable-ready.v1","download_calls":0,"automatic_conversion":false]);self.startBackend()
            }
        }
    }
    func startBackend() {
        guard let c = config else { preparationHTML("후보 실행 설정이 없거나 손상되었습니다. 변환을 시작하지 않았습니다."); record("config-blocked"); return }
        guard !c.portable || portablePrepared else { showPortableFailure("PORTABLE_SETUP_OUTPUT_INVALID");return }
        guard ownedLock(c) else { return }
        let process = Process(); process.executableURL = URL(fileURLWithPath: c.python); process.currentDirectoryURL = URL(fileURLWithPath: c.candidate_root)
        process.arguments = ["-B", c.candidate_root + "/run_omniforge.py", "web", "--state-project-root", c.state_project_root, "--port", "18885", "--state-root", c.state_root, "--synthetic-input-root", c.synthetic_input_root, "--native-owner", owner, "--native-parent-pid", String(ProcessInfo.processInfo.processIdentifier)]
        // Same verified pin as portable-prepare; startBackend runs only after that verification (portable.engine_scope).
        if c.portable { process.arguments?.insert("-I",at:0); process.arguments?.append(contentsOf:["--native-verified-manifest",c.portable_manifest_sha256 ?? ""]) }
        if c.user_folder_selection == true { process.arguments?.append("--native-user-folders") }
        var env = ProcessInfo.processInfo.environment; env["PYTHONDONTWRITEBYTECODE"] = "1"; process.environment = env
        if c.portable { process.environment=portableEnvironment() }
        // The backend shows work-end notices through this same app (see --notify below), so macOS puts the app's icon on them.
        if let own=Bundle.main.executablePath { process.environment?["OMNIFORGE_NOTIFIER"]=own }
        if let dir = evidence {
            let log = dir.appendingPathComponent("NATIVE-BACKEND.log")
            if !FileManager.default.fileExists(atPath: log.path) { _ = FileManager.default.createFile(atPath: log.path, contents: nil) }
            backendLog = try? FileHandle(forWritingTo: log); _ = try? backendLog?.seekToEnd(); process.standardOutput = backendLog; process.standardError = backendLog
        }
        process.terminationHandler = { p in DispatchQueue.main.async {
            self.record("owned-backend-exit", ["backend_pid": p.processIdentifier, "exit_status": p.terminationStatus, "reason": p.terminationReason.rawValue])
            if !self.shutdownInProgress { self.timer?.invalidate(); self.busy = false; self.status.button?.title = "OmniForge · 중단"; self.preparationHTML("로컬 코어가 중단되었습니다. 남은 작업은 보존됩니다. 종료 후 앱을 다시 열어 확인해 주세요.") }
        } }
        do { try process.run(); backend = process; record("owned-backend-start", ["backend_pid": process.processIdentifier, "arguments": process.arguments!]); scheduleStatusPolling(0.25); pollStatus() }
        catch { preparationHTML("로컬 코어를 시작하지 못했습니다. 다른 서버를 종료하거나 연결하지 않았습니다."); record("backend-start-blocked", ["error": error.localizedDescription]) }
    }
    // Ask quickly until the owned backend answers, then settle to 1 second.
    func scheduleStatusPolling(_ interval: TimeInterval) {
        timer?.invalidate(); timer = Timer(timeInterval: interval, repeats: true) { _ in self.pollStatus() }
        if let t = timer { RunLoop.main.add(t, forMode: .common); RunLoop.main.add(t, forMode: .modalPanel) }
    }
    func validStatusIdentity(_ payload: [String: Any], config c: NativeConfig, backend p: Process) -> Bool {
        NativeStatusIdentity.checks(payload,config:c,owner:owner,backendPID:Int(p.processIdentifier),parentPID:Int(ProcessInfo.processInfo.processIdentifier)).values.allSatisfy{$0}
    }
    func updateWorkerStatus(_ payload: [String: Any]) {
        lastStatus = payload; busy = payload["worker_active"] as? Bool ?? false
        let queues = payload["queues"] as? [[String: Any]] ?? []
        let remaining = queues.reduce(0) { $0 + ($1["remaining"] as? Int ?? 0) }
        let md = (payload["markdown_batch_workers"] as? [String: Any])?["active_count"] as? Int ?? 0
        let converting = queues.contains { $0["worker_active"] as? Bool == true }
        let candidates = NativeCandidateWork.isActive(payload)
        let working = md > 0 ? (converting ? "변환·MD 정리 중" : "MD 정리 중") : (candidates && !converting ? "후보 작업 중" : "변환 중")
        status.button?.title = busy ? "OmniForge · \(working)" : (remaining > 0 ? "OmniForge · 남은 \(remaining)" : "OmniForge · 대기")
        status.menu?.item(at: 2)?.title = busy ? "\(working) · 창을 닫아도 계속" : (remaining > 0 ? "남은 \(remaining)개 · 변환 이어하기 필요" : "작업 대기")
    }
    func pollStatus() {
        guard !pollInFlight, let c = config, let p = backend, p.isRunning else { return }
        pollInFlight = true
        var request = URLRequest(url: URL(string: "http://127.0.0.1:18885/api/native/status")!); request.timeoutInterval = 2
        URLSession.shared.dataTask(with: request) { bytes, response, error in DispatchQueue.main.async {
            self.pollInFlight = false
            guard let bytes = bytes, let payload = (try? JSONSerialization.jsonObject(with: bytes)) as? [String: Any] else { return }
            // Any answer ends the fast start-up polling, including an identity mismatch, so a blocked port is not logged 4 times a second.
            if (self.timer?.timeInterval ?? 1) < 1 && !self.shutdownInProgress && p.isRunning { self.scheduleStatusPolling(1) }
            let valid = error == nil && (response as? HTTPURLResponse)?.statusCode == 200 && self.validStatusIdentity(payload, config:c, backend:p)
            guard valid else {
                if self.connected && payload["nonce"] as? String == self.owner && payload["code_sha256"] as? String != c.code_sha256 {
                    self.connected = false; self.record("candidate-code-drift-blocked", ["expected":c.code_sha256,"actual":payload["code_sha256"] ?? NSNull()]); self.preparationHTML("후보 코드가 바뀌었습니다. 현재 작업 상태는 보존됩니다. 수정한 후보를 다시 빌드하고 앱을 다시 열어 주세요.")
                } else if !self.connected { self.record("backend-identity-blocked", ["response_schema":payload["schema"] ?? NSNull(),"mismatch_keys":NativeStatusIdentity.checks(payload,config:c,owner:self.owner,backendPID:Int(p.processIdentifier),parentPID:Int(ProcessInfo.processInfo.processIdentifier)).filter{!$0.value}.keys.sorted()]); self.preparationHTML("지정된 주소의 후보 소유를 확인할 수 없습니다. 다른 작업의 화면에 연결하지 않았습니다.") }
                return
            }
            self.updateWorkerStatus(payload)
            if !self.connected && self.offlinePolicyReady { self.connected = true; self.record("backend-identity-verified", payload); self.web.load(URLRequest(url: URL(string: "http://127.0.0.1:18885/")!)) }
        } }.resume()
    }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { return false }
    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool { reopen(); return true }
    @objc func reopen() { window.makeKeyAndOrderFront(nil); NSApp.activate(ignoringOtherApps: true); record("reopen", ["worker_active": busy, "backend_pid": backend?.processIdentifier ?? 0]) }
    @objc func quit() { NSApp.terminate(nil) }
    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        folderSelector?.cancel(nil)
        if let panel = folderPanel { window.endSheet(panel, returnCode: .cancel) }
        uploadSelector?.cancel(nil)
        if quitStatusBlockedAlert { return .terminateCancel }
        if shutdownInProgress || activeQuitAlert != nil || quitStatusInFlight { return .terminateLater }
        if portableSetupProcess?.isRunning == true { return stopPortableSetup() }
        if portableSetupProcess != nil { shutdownInProgress=true }
        guard let c = config, let p = backend, p.isRunning else { return normalTermination() }
        // Quit decisions never use the one-second menu cache. Read and verify
        // this owned candidate again before showing an alert or stopping it.
        quitStatusInFlight = true
        record("quit-status-check-start", ["cached_worker_active":busy,"backend_pid":p.processIdentifier])
        var request = URLRequest(url:URL(string:"http://127.0.0.1:18885/api/native/status")!); request.timeoutInterval = 2
        URLSession.shared.dataTask(with:request) { bytes,response,error in
            RunLoop.main.perform(inModes:[.default,.modalPanel,.eventTracking]) {
                self.quitStatusInFlight = false
                if !p.isRunning {
                    if self.normalTermination() == .terminateNow { NSApp.reply(toApplicationShouldTerminate:true) }
                    return
                }
                guard error == nil, (response as? HTTPURLResponse)?.statusCode == 200,
                      let bytes = bytes, let payload = (try? JSONSerialization.jsonObject(with:bytes)) as? [String:Any],
                      self.validStatusIdentity(payload, config:c, backend:p),
                      let mdStatus = payload["markdown_batch_workers"] as? [String:Any],
                      let mdCount = mdStatus["active_count"] as? Int, mdCount >= 0,
                      mdCount == 0 || payload["worker_active"] as? Bool == true else {
                    self.record("quit-status-check-blocked", ["backend_pid":p.processIdentifier,"owned_backend_preserved":true])
                    NSApp.reply(toApplicationShouldTerminate:false)
                    self.showQuitStatusUnavailable()
                    return
                }
                self.updateWorkerStatus(payload)
                self.record("quit-status-verified", ["worker_active":self.busy,"markdown_batch_active_count":mdCount,"backend_pid":p.processIdentifier,"decision_source":"fresh_identity_verified"])
                if self.busy { self.showQuitConfirmation(payload) }
                else if self.normalTermination() == .terminateNow { NSApp.reply(toApplicationShouldTerminate:true) }
            }
        }.resume()
        return .terminateLater
    }
    func showQuitStatusUnavailable() {
        reopen()
        let alert = NSAlert(); alert.messageText = "작업 상태를 확인할 수 없습니다."
        alert.informativeText = "앱과 로컬 코어를 종료하지 않았습니다. 완료 사본과 규칙은 보존됩니다. 연결 상태를 확인한 뒤 종료를 다시 선택해 주세요. 미완료 MD 정리는 다시 열어 새 미리보기를 만들고 직접 적용해야 합니다."
        alert.addButton(withTitle:"확인"); activeQuitAlert = alert; quitStatusBlockedAlert = true
        record("quit-status-unavailable-shown")
        alert.beginSheetModal(for:window) { _ in self.activeQuitAlert = nil; self.quitStatusBlockedAlert = false; self.record("quit-status-unavailable-dismissed") }
    }
    func showQuitConfirmation(_ payload: [String:Any]) {
        reopen()
        let md = (payload["markdown_batch_workers"] as? [String:Any])?["active_count"] as? Int ?? 0
        let converting = (payload["queues"] as? [[String:Any]] ?? []).contains { $0["worker_active"] as? Bool == true }
        let alert = NSAlert()
        if md > 0 {
            alert.messageText = converting ? "작업을 중단하고 종료할까요?" : "MD 정리를 중단하고 종료할까요?"
            alert.informativeText = "완료한 변환 결과·MD 사본과 규칙은 보존됩니다. 처리 중인 MD 미리보기·적용은 중단됩니다. 다시 앱을 연 뒤 자료를 열어 새 미리보기를 만들고 직접 적용하세요." + (converting ? " 변환의 남은 작업은 이어하기로 재개할 수 있습니다." : "")
            alert.addButton(withTitle:converting ? "계속 작업" : "계속 정리")
            alert.addButton(withTitle:"중단 후 종료")
        } else if NativeCandidateWork.isActive(payload) {
            alert.messageText = "후보 작업을 중단하고 종료할까요?"
            alert.informativeText = "완료한 후보와 기존 결과는 보존됩니다. 다시 앱을 연 뒤 품질 다시 확인 또는 엔진·출력에서 보존된 후보 작업을 확인하고, 필요한 구간을 재시도하세요." + (converting ? " 변환의 남은 작업은 이어하기로 재개할 수 있습니다." : "")
            alert.addButton(withTitle:"계속 작업"); alert.addButton(withTitle:"중단 후 종료")
        } else {
            alert.messageText = "변환을 중단하고 종료할까요?"
            alert.informativeText = "남은 변환 작업을 저장하고 종료합니다. 다시 앱을 연 뒤 이어하기를 눌러 재개할 수 있습니다."
            alert.addButton(withTitle:"계속 변환"); alert.addButton(withTitle:"저장 후 종료")
        }
        activeQuitAlert = alert
        record("quit-confirmation-shown", ["markdown_batch_active_count":md,"conversion_worker_active":converting,"decision_source":"fresh_identity_verified"])
        alert.beginSheetModal(for:window) { response in
            self.activeQuitAlert = nil
            if response == .alertFirstButtonReturn { self.record("quit-cancelled"); NSApp.reply(toApplicationShouldTerminate:false) }
            else { self.record("quit-confirmed"); if self.normalTermination() == .terminateNow { NSApp.reply(toApplicationShouldTerminate:true) } }
        }
    }
    func quitPreparationFailed(_ code: String) {
        shutdownInProgress = false
        record("quit-save-blocked", ["code":code,"forced_stop":false,"saved_success":false])
        NSApp.reply(toApplicationShouldTerminate:false)
        preparationHTML("저장과 안전 중단을 확인하지 못해 종료하지 않았습니다.\n확인 코드: " + code + "\n앱 메뉴에서 종료를 다시 선택하면 상태를 재검사합니다. 보호 중단과 기존 결과는 보존됩니다.")
    }
    func normalTermination() -> NSApplication.TerminateReply {
        if portableSetupProcess?.isRunning == true { return stopPortableSetup() }
        guard let p = backend else { record("normal-quit", ["ownedBackend":false]); releaseLock(); return .terminateNow }
        guard p.isRunning, let c = config else {
            // An exited core is not evidence that pending work was saved.
            record("quit-core-unavailable", ["saved_success":false,"exit_status":p.terminationStatus])
            releaseLock(); return .terminateNow
        }
        shutdownInProgress = true
        record("quit-save-start", ["backend_pid":p.processIdentifier])
        preparationHTML("저장 중 · 새 작업 시작을 막고 검증된 진행 위치와 작업 중단을 확인합니다. 아직 앱을 종료하지 않았습니다.")
        var sessionRequest = URLRequest(url:URL(string:"http://127.0.0.1:18885/api/session")!)
        sessionRequest.timeoutInterval = 3
        URLSession.shared.dataTask(with:sessionRequest) { data,response,error in
            guard error == nil, (response as? HTTPURLResponse)?.statusCode == 200,
                  let data=data, let session=(try? JSONSerialization.jsonObject(with:data)) as? [String:Any],
                  let token=session["token"] as? String else {
                RunLoop.main.perform(inModes:[.default,.modalPanel,.eventTracking]) { self.quitPreparationFailed("SESSION_UNAVAILABLE") }; return
            }
            self.pollQuitPreparation(token:token,config:c,backend:p,deadline:Date().addingTimeInterval(90))
        }.resume()
        return .terminateLater
    }
    func pollQuitPreparation(token:String,config c:NativeConfig,backend p:Process,deadline:Date,retry:Bool = true) {
            var request=URLRequest(url:URL(string:"http://127.0.0.1:18885/api/native/prepare-quit")!)
            request.httpMethod="POST"; request.timeoutInterval=90
            request.setValue("application/json",forHTTPHeaderField:"Content-Type")
            request.setValue("http://127.0.0.1:18885",forHTTPHeaderField:"Origin")
            request.setValue(token,forHTTPHeaderField:"X-Omniforge-Token")
            request.httpBody=try? JSONSerialization.data(withJSONObject:["nonce":owner,"retry":retry])
            URLSession.shared.dataTask(with:request) { bytes,response,error in
                RunLoop.main.perform(inModes:[.default,.modalPanel,.eventTracking]) {
                    let payload=bytes.flatMap { (try? JSONSerialization.jsonObject(with:$0)) as? [String:Any] }
                    guard error == nil, (response as? HTTPURLResponse)?.statusCode == 200, let payload=payload,
                          p.isRunning, self.validStatusIdentity(payload,config:c,backend:p),
                          payload["worker_state_unknown"] as? Bool != true else {
                        let raw=payload?["error"] as? String ?? "SAVE_NOT_CONFIRMED"
                        let code=raw.range(of:"^[A-Z][A-Z0-9_]{0,119}$",options:.regularExpression) != nil ? raw : "SAVE_NOT_CONFIRMED"
                        self.quitPreparationFailed(code); return
                    }
                    if payload["shutdown_state"] as? String == "saving", Date() < deadline {
                        DispatchQueue.global().asyncAfter(deadline:.now()+0.5) { RunLoop.main.perform(inModes:[.default,.modalPanel,.eventTracking]) { self.pollQuitPreparation(token:token,config:c,backend:p,deadline:deadline,retry:false) } }; return
                    }
                    guard payload["ready_to_quit"] as? Bool == true, payload["worker_active"] as? Bool == false else {
                        let raw=payload["shutdown_error"] as? String ?? "SAVE_NOT_CONFIRMED"
                        let code=raw.range(of:"^[A-Z][A-Z0-9_]{0,119}$",options:.regularExpression) != nil ? raw : "SAVE_NOT_CONFIRMED"
                        self.quitPreparationFailed(code); return
                    }
                    let protective=(payload["protective_stops"] as? [Any])?.count ?? 0
                    self.record("quit-save-verified",["backend_pid":p.processIdentifier,"auto_resume":false,"protective_stop_count":protective])
                    if protective > 0 { self.preparationHTML("보호 중단 상태로 저장하고 종료합니다.\n보호 중단 기록과 완료한 결과는 보존됩니다. 다음에 앱을 열어도 자동으로 이어 하지 않습니다. 원인을 확인한 뒤 직접 다시 시작해 주세요.") }
                    self.timer?.invalidate()
                    self.record("normal-stop-request",["backend_pid":p.processIdentifier]); p.interrupt()
                    DispatchQueue.global().async {
                        let deadline=Date().addingTimeInterval(15)
                        while p.isRunning && Date()<deadline { Thread.sleep(forTimeInterval:0.2) }
                        RunLoop.main.perform(inModes:[.default,.modalPanel,.eventTracking]) {
                            guard !p.isRunning else { self.quitPreparationFailed("OWNED_BACKEND_STOP_PENDING"); return }
                            guard p.terminationReason == .exit, p.terminationStatus == 0 else { self.quitPreparationFailed("OWNED_BACKEND_EXIT_FAILED"); return }
                            self.record("normal-quit",["ownedBackend":true,"backend_exit_status":0,"saved_success":true])
                            self.releaseLock(); NSApp.reply(toApplicationShouldTerminate:true)
                        }
                    }
                }
            }.resume()
    }
    func stopPortableSetup() -> NSApplication.TerminateReply {
        guard let process=portableSetupProcess,process.isRunning else { releaseLock();return .terminateNow }
        shutdownInProgress=true;record("portable-setup-stop-request",["setup_pid":process.processIdentifier,"signal":"SIGTERM","owned_child_only":true]);process.terminate()
        DispatchQueue.global().async {
            let deadline=Date().addingTimeInterval(15)
            while process.isRunning && Date()<deadline { Thread.sleep(forTimeInterval:0.2) }
            RunLoop.main.perform(inModes:[.default,.modalPanel,.eventTracking]) {
                if process.isRunning {
                    self.shutdownInProgress=false;self.record("portable-setup-stop-pending",["setup_pid":process.processIdentifier,"forced_stop":false]);self.preparationHTML("엔진 준비의 안전 종료가 아직 완료되지 않았습니다. 작업을 강제로 종료하지 않았습니다. 잠시 뒤 메뉴에서 종료를 다시 선택해 주세요.");NSApp.reply(toApplicationShouldTerminate:false)
                } else {
                    self.record("portable-setup-stopped",["setup_pid":process.processIdentifier,"forced_stop":false]);self.portableSetupProcess=nil;self.releaseLock();NSApp.reply(toApplicationShouldTerminate:true)
                }
            }
        }
        return .terminateLater
    }
    func releaseLock() { if lockFD >= 0 { _ = flock(lockFD, LOCK_UN); _ = Darwin.close(lockFD); lockFD = -1 }; try? backendLog?.close() }
    func folderDropAvailable() -> Bool {
        connected && backend?.isRunning == true && !busy && !shutdownInProgress &&
        !quitStatusInFlight && activeQuitAlert == nil && folderSelector == nil &&
        folderPanel == nil && window?.attachedSheet == nil && NSApp.modalWindow == nil
    }
    func folderDragFeedback(_ active: Bool, point: [Double]? = nil) {
        // The pointer position is extra: tabs with one folder field ignore it; ① uses it to mark the field under the pointer.
        let at = point.map { ",{x:\($0[0]),y:\($0[1])}" } ?? ""
        web.evaluateJavaScript("window.omniforgeFolderDragActive?.(\(active ? "true" : "false")\(at))", completionHandler:nil)
    }
    // The drag position as the page sees it: origin at the top-left of the web view, in CSS px (page zoom undone).
    func folderDragPoint(_ sender: NSDraggingInfo) -> [Double]? {
        let p = web.convert(sender.draggingLocation, from:nil), size = web.bounds.size
        guard size.width > 0, size.height > 0, p.x >= 0, p.y >= 0, p.x <= size.width, p.y <= size.height else { return nil }
        let zoom = web.pageZoom > 0 ? web.pageZoom : 1
        let y = web.isFlipped ? p.y : size.height - p.y
        return [Double(p.x / zoom), Double(y / zoom)]
    }
    func rejectFolderDrop(_ code: String) {
        record("native-folder-drop-rejected", ["reason":code,"automatic_conversion":false])
        if let bytes = try? JSONSerialization.data(withJSONObject:[code]), let json = String(data:bytes,encoding:.utf8) {
            web.evaluateJavaScript("window.omniforgeNativeFolderDropRejected?.(...\(json))", completionHandler:nil)
        }
        folderDragFeedback(false)
    }
    // One folder, or one plain file whose folder is offered instead (the page asks before using it).
    func validatedDropFolder(_ urls: [URL]) -> (path:String?, error:String?, file:String?) {
        guard urls.count == 1, let url = urls.first, url.isFileURL,
              url.host == nil || url.host == "", url.path.hasPrefix("/") else { return (nil,"DROP_FOLDER_ONLY",nil) }
        let raw = url.standardizedFileURL
        guard raw.path == raw.resolvingSymlinksInPath().path else { return (nil,"DROP_SYMLINK",nil) }
        guard let values = try? raw.resourceValues(forKeys:[.isDirectoryKey,.isSymbolicLinkKey,.isRegularFileKey,.isAliasFileKey]),
              values.isSymbolicLink != true, values.isAliasFile != true else { return (nil,"DROP_UNAVAILABLE",nil) }
        var folder = raw, file: String? = nil
        if values.isDirectory != true {
            guard values.isRegularFile == true else { return (nil,"DROP_FOLDER_ONLY",nil) }
            folder = raw.deletingLastPathComponent().standardizedFileURL; file = raw.lastPathComponent
            guard folder.path == folder.resolvingSymlinksInPath().path else { return (nil,"DROP_SYMLINK",nil) }
        }
        guard let c = config else { return (nil,"DROP_UNAVAILABLE",nil) }
        let root = canonical(c.user_folder_selection == true ? NSHomeDirectory() : c.synthetic_input_root)
        guard folder.path == root || folder.path.hasPrefix(root + "/") else { return (nil,"DROP_SCOPE",nil) }
        return (folder.path,nil,file)
    }
    func folderDragURLs(_ sender: NSDraggingInfo) -> [URL] {
        (sender.draggingPasteboard.readObjects(forClasses:[NSURL.self],options:[.urlReadingFileURLsOnly:true]) as? [URL]) ?? []
    }
    @discardableResult func beginFolderDrag(_ urls: [URL], sequence: Int, ready: ((FolderDragContext?) -> Void)? = nil) -> Bool {
        folderDragContext = nil; folderDragSequence = sequence
        guard folderDropAvailable() else { rejectFolderDrop("DROP_BUSY"); ready?(nil); return false }
        let checked = validatedDropFolder(urls)
        guard let path = checked.path else { rejectFolderDrop(checked.error ?? "DROP_UNAVAILABLE"); ready?(nil); return false }
        let context = FolderDragContext(sequence:sequence,path:path); context.file = checked.file; folderDragContext = context
        web.evaluateJavaScript("window.omniforgeFolderDropState?.()") { value, error in
            guard self.folderDragContext?.token == context.token, self.folderDropAvailable(), error == nil,
                  let state = value as? [String:Any], state["allowed"] as? Bool == true,
                  let tab = state["tab"] as? String, ["convert","md","mask","ai","links","vault"].contains(tab),
                  let epoch = state["epoch"] as? Int else { self.folderDragFeedback(false); ready?(nil); return }
            context.tab = tab; context.epoch = epoch; context.ready = true
            self.folderDragFeedback(true); ready?(context)
        }
        return true
    }
    func folderDrag(_ sender: NSDraggingInfo) -> NSDragOperation {
        guard folderDropAvailable() else { endFolderDrag(); return [] }
        if folderDragSequence != sender.draggingSequenceNumber {
            _ = beginFolderDrag(folderDragURLs(sender),sequence:sender.draggingSequenceNumber)
        }
        if let context = folderDragContext, context.ready, let at = folderDragPoint(sender) {
            // Tell the page only when the pointer moved a little, not on every periodic update.
            if context.hover == nil || abs(context.hover![0] - at[0]) + abs(context.hover![1] - at[1]) >= 4 {
                context.hover = at; folderDragFeedback(true, point:at)
            }
        }
        return folderDragContext?.ready == true ? .copy : []
    }
    func endFolderDrag() { folderDragContext = nil; folderDragSequence = nil; folderDragFeedback(false) }
    func folderDropReady(_ sender: NSDraggingInfo) -> Bool {
        guard folderDropAvailable(), let context = folderDragContext, context.ready,
              context.sequence == sender.draggingSequenceNumber else { return false }
        return validatedDropFolder(folderDragURLs(sender)).path == context.path
    }
    func finishFolderDrop(_ context: FolderDragContext, done: ((Bool) -> Void)? = nil) {
        guard folderDropAvailable(), validatedDropFolder([URL(fileURLWithPath:context.path)]).path == context.path,
              let c = config, let p = backend else { rejectFolderDrop("DROP_BUSY"); done?(false); return }
        folderDragContext = nil; folderDragFeedback(false)
        // The status of a state with many past queues takes a few seconds (0.6–2.9 s measured, idle). Two seconds turned a
        // slow answer into "cannot read the folder"; the identity check itself is unchanged, only the wait is longer and
        // a slow or failed answer is named for what it is.
        var request = URLRequest(url:URL(string:"http://127.0.0.1:18885/api/native/status")!); request.timeoutInterval = 6
        URLSession.shared.dataTask(with:request) { bytes,response,error in DispatchQueue.main.async {
            guard error == nil, (response as? HTTPURLResponse)?.statusCode == 200, let bytes = bytes else {
                self.record("native-folder-drop-status-failed",["timed_out":(error as? URLError)?.code == .timedOut,"http_status":(response as? HTTPURLResponse)?.statusCode ?? 0])
                self.rejectFolderDrop("DROP_SLOW"); done?(false); return
            }
            guard let payload = (try? JSONSerialization.jsonObject(with:bytes)) as? [String:Any],
                  self.validStatusIdentity(payload,config:c,backend:p) else { self.rejectFolderDrop("DROP_UNAVAILABLE"); done?(false); return }
            self.updateWorkerStatus(payload)
            guard self.folderDropAvailable(), self.validatedDropFolder([URL(fileURLWithPath:context.path)]).path == context.path else { self.rejectFolderDrop("DROP_BUSY"); done?(false); return }
            let point: Any = context.point.map { ["x":$0[0],"y":$0[1]] as [String:Double] } ?? NSNull()
            guard let data = try? JSONSerialization.data(withJSONObject:[context.path,context.tab,context.epoch,context.file ?? NSNull(),point] as [Any]),
                  let json = String(data:data,encoding:.utf8) else { self.rejectFolderDrop("DROP_UNAVAILABLE"); done?(false); return }
            let script = "((path,tab,epoch,file,point)=>{const state=window.omniforgeFolderDropState?.();if(!state||!state.allowed||state.tab!==tab||state.epoch!==epoch)return false;return window.omniforgeNativeFolderDropped?.(path,file,point)===true;})(...\(json))"
            self.web.evaluateJavaScript(script) { value,error in
                let accepted = error == nil && value as? Bool == true
                self.record("native-folder-drop-delivered",["accepted":accepted,"tab":context.tab,"epoch":context.epoch,"from_file":context.file != nil,"automatic_conversion":false,"fresh_owned_worker_check":true])
                if !accepted { self.rejectFolderDrop("DROP_STALE") }; done?(accepted)
            }
        } }.resume()
    }
    func performFolderDrop(_ sender: NSDraggingInfo) -> Bool {
        guard folderDropReady(sender), let context = folderDragContext else { rejectFolderDrop("DROP_STALE"); endFolderDrag(); return false }
        record("native-folder-drop-appkit",["folder_count":1,"automatic_conversion":false,"sequence":context.sequence])
        context.point = folderDragPoint(sender)
        finishFolderDrop(context); return true
    }
    func validUploadFile(_ url: URL) -> Bool {
        let raw = url.standardizedFileURL
        guard raw.isFileURL, raw.path == raw.resolvingSymlinksInPath().path, raw.pathExtension.lowercased() == "xlsx", FileManager.default.isReadableFile(atPath:raw.path), let values = try? raw.resourceValues(forKeys:[.isRegularFileKey,.isSymbolicLinkKey,.isAliasFileKey]), values.isRegularFile == true, values.isSymbolicLink != true, values.isAliasFile != true else { return false }
        return true
    }
    func finishUpload(_ urls: [URL]?) {
        guard let completion = uploadCompletion else { return }
        uploadCompletion = nil; uploadPanel = nil; uploadSelector = nil; uploadDiagnosticURL = nil
        record("native-upload-completion", ["accepted":urls != nil,"file_count":urls?.count ?? 0,"extension":"xlsx","path_recorded":false])
        completion(urls)
    }
    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters, initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void) {
        guard webView === web, connected, !shutdownInProgress, uploadPanel == nil, folderSelector == nil, frame.isMainFrame, frame.request.url?.host == "127.0.0.1", frame.request.url?.port == 18885 else { completionHandler(nil); record("native-upload-open-blocked",["path_recorded":false]); return }
        guard let c = config else { completionHandler(nil); return }
        uploadCompletion = completionHandler
        let allowed = c.user_folder_selection == true ? NSHomeDirectory() : c.synthetic_input_root
        let picker = XlsxSelector(root:allowed,parent:window,record:{ event,fields in self.record(event,fields) }) { url in
            if let url = url, self.validUploadFile(url) { self.finishUpload([url]) } else { self.finishUpload(nil) }
        }
        uploadSelector = picker; uploadPanel = picker.panel
        _ = picker.navigate(allowed)
        record("native-upload-open",["extension":"xlsx","single_file":true,"path_recorded":false,"implementation":"own AppKit NSPanel/NSTableView"])
        picker.show()
    }
    func diagnosticUploadNavigate(_ path: String) -> Bool {
        guard let picker = uploadSelector, let c = config else { return false }
        let raw = URL(fileURLWithPath:path).standardizedFileURL, allowed = URL(fileURLWithPath:c.synthetic_input_root).standardizedFileURL.resolvingSymlinksInPath().path
        guard raw.path == raw.resolvingSymlinksInPath().path, raw.path == allowed || raw.path.hasPrefix(allowed + "/"), let values = try? raw.resourceValues(forKeys:[.isDirectoryKey,.isSymbolicLinkKey,.isAliasFileKey]), values.isSymbolicLink != true,values.isAliasFile != true else { return false }
        if values.isDirectory == true { uploadDiagnosticURL = nil; return picker.navigate(raw.path) }
        guard validUploadFile(raw),picker.selectFixture(raw) else { return false }
        uploadDiagnosticURL = raw; return true
    }
    func diagnosticUploadAccept() -> Bool {
        guard let picker = uploadSelector, picker.panel.isVisible, picker.chooseButton.isEnabled else { record("native-upload-diagnostic-open-unavailable",["path_recorded":false]);return false }
        picker.chooseButton.performClick(nil);record("native-upload-diagnostic-open-action",["actual_button":true,"path_recorded":false]);return true
    }
    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
        guard message.name == "omniforgeNative", let body = message.body as? [String:Any] else { return }
        if body["action"] as? String == "retryPortableSetup" {
            guard message.frameInfo.isMainFrame,!args.contains("--self-test"),!connected,portableSetupError != nil,web.url?.scheme == "about" || web.url == nil else { return }
            beginPortableSetup();return
        }
        if body["action"] as? String == "quit" {
            guard connected, message.frameInfo.isMainFrame,
                  message.frameInfo.request.url?.scheme == "http",
                  message.frameInfo.request.url?.host == "127.0.0.1",
                  message.frameInfo.request.url?.port == 18885 else { return }
            quit(); return
        }
        if body["action"] as? String == "openFolderPrivacy" {
            // Opens one fixed System Settings pane (Files and Folders). The page sends no address or path, and the app
            // changes no permission: the user turns the folder on there.
            guard connected, message.frameInfo.isMainFrame,
                  message.frameInfo.request.url?.scheme == "http",
                  message.frameInfo.request.url?.host == "127.0.0.1",
                  message.frameInfo.request.url?.port == 18885,
                  let pane = URL(string:"x-apple.systempreferences:com.apple.preference.security?Privacy_FilesAndFolders") else { return }
            record("native-folder-privacy-opened",["opened":NSWorkspace.shared.open(pane)]); return
        }
        if body["action"] as? String == "chooseSources", let id = body["id"] as? String {
            guard message.frameInfo.isMainFrame, message.frameInfo.request.url?.host == "127.0.0.1" else { return }
            chooseSources(id: id, startPath: body["startPath"] as? String ?? ""); return
        }
        guard body["action"] as? String == "chooseFolder", let id = body["id"] as? String, let inputId = body["inputId"] as? String else { return }
        chooseFolder(id: id, inputId: inputId, startPath: body["startPath"] as? String ?? "")
    }
    func windowShouldClose(_ sender: NSWindow) -> Bool {
        folderSelector?.cancel(nil)
        if let panel = folderPanel { window.endSheet(panel, returnCode: .cancel) }
        uploadSelector?.cancel(nil)
        record("native-window-close", ["worker_active":busy,"backend_pid":backend?.processIdentifier ?? 0])
        return true
    }
    // startPath: the folder picked last (sent by the page). The window opens there; a missing, closed or
    // out-of-range start falls back to the allowed root (the home folder), never to the app's own work folder.
    // The system Finder panel (2026-12-24, user request) is used where the user may pick anywhere in the home folder:
    // one folder for either side, with Finder's own [새 폴더], or several source folders and files at once. The
    // fixed-root modes (self-test, synthetic input) keep the app's own FolderSelector below.
    var usesFinderPanel: Bool { config?.user_folder_selection == true && !args.contains("--self-test") }
    func finderPanel(startPath: String, root: String) -> NSOpenPanel {
        let panel = NSOpenPanel(); panel.delegate = self; panel.showsHiddenFiles = false; panel.treatsFilePackagesAsDirectories = false
        var start = root, isDirectory: ObjCBool = false
        if startPath.hasPrefix("/"), SourceSelectionRules.problem(startPath, root: root) == nil,
           FileManager.default.fileExists(atPath: startPath, isDirectory: &isDirectory), isDirectory.boolValue { start = startPath }
        panel.directoryURL = URL(fileURLWithPath: start, isDirectory: true)
        folderPanel = panel; folderPanelRoot = root
        return panel
    }
    // Finder asks this for every picked item before it closes: an item outside the home folder or reached through a
    // link is refused there, with the reason, and the panel stays open.
    func panel(_ sender: Any, validate url: URL) throws {
        if let problem = SourceSelectionRules.problem(url.path, root: folderPanelRoot) { throw NSError(domain: "OmniForge", code: 1, userInfo: [NSLocalizedDescriptionKey: problem]) }
    }
    func chooseFolderInFinder(id: String, inputId: String, startPath: String, root: String) {
        let panel = finderPanel(startPath: startPath, root: root)
        panel.canChooseDirectories = true; panel.canChooseFiles = false; panel.allowsMultipleSelection = false; panel.canCreateDirectories = true
        panel.message = "폴더를 고르세요. 새 폴더는 아래 [새 폴더]로 만들 수 있어요."; panel.prompt = "이 폴더 고르기"
        record("native-finder-folder-panel-open", ["input_id":inputId])
        panel.beginSheetModal(for: window) { response in
            self.folderPanel = nil
            var selected = ""
            if response == .OK, let url = panel.url, SourceSelectionRules.problem(url.path, root: root) == nil { selected = SourceSelectionRules.standard(url.path) }
            self.record(selected.isEmpty ? "native-finder-folder-cancelled" : "native-finder-folder-selected", ["path":selected,"input_id":inputId])
            if let data = try? JSONSerialization.data(withJSONObject:[id,inputId,selected]), let json = String(data:data,encoding:.utf8) { self.web.evaluateJavaScript("window.__omniforgeNativeFolderPicked(...\(json))",completionHandler:nil) }
        }
    }
    // Several source folders and files. The page gets {parent, items} (items empty = the whole folder), {error}, or
    // an empty parent when the panel was cancelled.
    func answerSources(_ id: String, _ result: [String:Any]) {
        if let data = try? JSONSerialization.data(withJSONObject:[id,result]), let json = String(data:data,encoding:.utf8) { web.evaluateJavaScript("window.__omniforgeNativeSourcesPicked(...\(json))",completionHandler:nil) }
    }
    func answerFolder(_ id: String, _ inputId: String, _ path: String) {
        if let data = try? JSONSerialization.data(withJSONObject:[id,inputId,path]), let json = String(data:data,encoding:.utf8) { web.evaluateJavaScript("window.__omniforgeNativeFolderPicked(...\(json))",completionHandler:nil) }
    }
    func chooseSources(id: String, startPath: String) {
        // The page always gets an answer (an empty one reads as cancelled), so it never waits on a panel that did not open.
        guard connected, folderSelector == nil, folderPanel == nil, window.attachedSheet == nil else { answerSources(id, ["parent":"","items":[String]()]); return }
        // Fixed-root modes keep the app's own one-folder picker; its answer comes back as a whole folder.
        guard usesFinderPanel else { chooseFolder(id: id, inputId: "of-vault-source-native", startPath: startPath, asSources: true); return }
        let root = canonical(NSHomeDirectory())
        let panel = finderPanel(startPath: startPath, root: root)
        panel.canChooseDirectories = true; panel.canChooseFiles = true; panel.allowsMultipleSelection = true; panel.canCreateDirectories = false
        panel.message = "변환할 폴더나 파일을 고르세요. ⌘ 또는 ⇧ 를 누른 채 누르면 여러 개를 고를 수 있어요."; panel.prompt = "고르기"
        record("native-finder-sources-panel-open", ["path_recorded":false])
        panel.beginSheetModal(for: window) { response in
            self.folderPanel = nil
            var result: [String:Any] = ["parent":"","items":[String]()]
            if response == .OK {
                let plan = SourceSelectionRules.plan(panel.urls.map { $0.path }, root: root)
                if let parent = plan.parent { result = ["parent":parent,"items":plan.items] } else { result = ["parent":"","items":[String](),"error":plan.error ?? "고른 항목을 확인할 수 없어요."] }
            }
            self.record("native-finder-sources-result", ["accepted":!((result["parent"] as? String) ?? "").isEmpty,"item_count":(result["items"] as? [String])?.count ?? 0,"path_recorded":false])
            self.answerSources(id, result)
        }
    }
    func chooseFolder(id: String, inputId: String, startPath: String = "", asSources: Bool = false) {
        guard let c = config, connected, folderSelector == nil, folderPanel == nil else { if asSources { answerSources(id, ["parent":"","items":[String]()]) } else { answerFolder(id, inputId, "") }; return }
        if usesFinderPanel { guard window.attachedSheet == nil else { answerFolder(id, inputId, ""); return }; chooseFolderInFinder(id: id, inputId: inputId, startPath: startPath, root: canonical(NSHomeDirectory())); return }
        let allowed = c.user_folder_selection == true ? NSHomeDirectory() : (inputId == "output-root" ? c.output_root : c.synthetic_input_root)
        record("native-owned-folder-picker-open", ["allowed_root":allowed,"input_id":inputId,"implementation":"own AppKit NSPanel/NSTableView; inaccessible NSOpenPanel not reused"])
        let picker = FolderSelector(root: allowed, parent: window, record: { event, fields in self.record(event, fields) }) { path in
            self.folderSelector = nil
            let selected = path ?? ""
            self.record(path == nil ? "native-owned-folder-cancelled" : "native-owned-folder-selected", ["path":selected,"input_id":inputId])
            if asSources { self.answerSources(id, ["parent":selected,"items":[String]()]) } else { self.answerFolder(id, inputId, selected) }
        }
        if c.user_folder_selection == true, startPath.hasPrefix("/"), !startPath.contains("\0") { _ = picker.navigate(startPath, fallback: allowed) }
        folderSelector = picker
        picker.show()
    }
    func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = navigationAction.request.url else { decisionHandler(.cancel); return }
        if url.scheme == "about" || (url.scheme == "http" && url.host == "127.0.0.1" && url.port == 18885 && connected) { decisionHandler(navigationAction.shouldPerformDownload ? .download : .allow) } else { record("navigation-blocked", ["scheme": url.scheme ?? ""]); decisionHandler(.cancel) }
    }
    func webView(_ webView: WKWebView, decidePolicyFor navigationResponse: WKNavigationResponse, decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
        decisionHandler(navigationResponse.canShowMIMEType ? .allow : .download)
    }
    func webView(_ webView: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload) { download.delegate = self }
    func webView(_ webView: WKWebView, navigationResponse: WKNavigationResponse, didBecome download: WKDownload) { download.delegate = self }
    func download(_ download: WKDownload, decideDestinationUsing response: URLResponse, suggestedFilename: String, completionHandler: @escaping (URL?) -> Void) {
        guard let c = config, let source = response.url, source.scheme == "http", source.host == "127.0.0.1", source.port == 18885 else { completionHandler(nil); return }
        let base = URL(fileURLWithPath: suggestedFilename).lastPathComponent
        guard !base.isEmpty, !base.hasPrefix("."), base.hasSuffix(".md") || base.hasSuffix(".zip") || (base.hasSuffix(".xlsx") && source.path == "/api/markdown-batch/name-template.xlsx") else { completionHandler(nil); return }
        let dir = URL(fileURLWithPath: c.downloads_root, isDirectory: true); try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        let destination = dir.appendingPathComponent(UUID().uuidString + "-" + base)
        downloadPaths[ObjectIdentifier(download)] = destination
        record("native-download-start", ["url": source.absoluteString, "path": destination.path, "suggested_name": base, "content_type": response.mimeType ?? "", "content_length": response.expectedContentLength])
        completionHandler(destination)
    }
    func downloadDidFinish(_ download: WKDownload) { let key = ObjectIdentifier(download); let path = downloadPaths[key]; record("native-download-finish", ["path": path?.path ?? "", "backend_owner": owner]); downloadPaths.removeValue(forKey: key) }
    func download(_ download: WKDownload, didFailWithError error: Error, resumeData: Data?) { let key = ObjectIdentifier(download); record("native-download-failed", ["path": downloadPaths[key]?.path ?? "", "error": error.localizedDescription]); downloadPaths.removeValue(forKey: key) }
    func setupControl() {
        guard let i = args.firstIndex(of: "--test-control"), i+1 < args.count, let dir = evidence else { return }
        let commandURL = URL(fileURLWithPath: args[i+1]).standardizedFileURL
        guard commandURL.deletingLastPathComponent().path == dir.standardizedFileURL.path else { record("test-control-blocked"); return }
        if let data = try? Data(contentsOf: commandURL), let initial = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] { lastCommandID = initial["id"] as? String ?? "" }
        record("test-control-enabled", ["path": commandURL.path, "scope": "explicit owned app diagnostic commands; no OS automation"])
        controlTimer = Timer.scheduledTimer(withTimeInterval: 0.3, repeats: true) { _ in
            guard let data = try? Data(contentsOf: commandURL), let command = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any], let id = command["id"] as? String, id.count <= 80, id.range(of: "^[A-Za-z0-9_-]+$", options: .regularExpression) != nil, id != self.lastCommandID, let action = command["action"] as? String else { return }
            self.lastCommandID = id
            self.record("test-control-command", ["id": id, "action": action])
            func reply(_ result: Any) { let payload: [String:Any] = ["id": id, "action": action, "result": result, "windowNumber": self.window.windowNumber, "visible": self.window.isVisible, "backend_pid": self.backend?.processIdentifier ?? 0, "worker_active": self.busy]; if let bytes = try? JSONSerialization.data(withJSONObject: payload, options: [.prettyPrinted,.sortedKeys]) { try? bytes.write(to: dir.appendingPathComponent("NATIVE-RESPONSE-" + id + ".json")) } }
            switch action {
            case "snapshot": self.snapshot("NATIVE-" + id) { reply(true) }
            case "close": self.window.standardWindowButton(.closeButton)?.performClick(nil); reply(true)
            case "reopen": self.status.menu?.performActionForItem(at: 0); reply(true)
            case "resize-minimum": self.window.setContentSize(self.window.contentMinSize); reply(["width":self.web.bounds.width,"height":self.web.bounds.height])
            case "resize-default": self.window.setContentSize(NSSize(width:1100,height:760)); reply(["width":self.web.bounds.width,"height":self.web.bounds.height])
            case "status": reply(self.lastStatus)
            case "edit-state":
                reply(["key_window":self.window.isKeyWindow, "first_responder":self.window.firstResponder.map { String(describing:type(of:$0)) } ?? "nil", "paste_target":NSApp.target(forAction:NSSelectorFromString("paste:")).map { String(describing:type(of:$0)) } ?? "nil"])
            case "web-click":
                guard let x = command["x"] as? Double, let y = command["y"] as? Double,
                      x >= 0, y >= 0, x < self.web.bounds.width, y < self.web.bounds.height else { reply(false); return }
                let point = self.web.convert(NSPoint(x:x,y:self.web.isFlipped ? y : self.web.bounds.height-y),to:nil)
                self.window.makeKeyAndOrderFront(nil)
                for type: NSEvent.EventType in [.leftMouseDown,.leftMouseUp] {
                    if let event = NSEvent.mouseEvent(with:type,location:point,modifierFlags:[],timestamp:ProcessInfo.processInfo.systemUptime,windowNumber:self.window.windowNumber,context:nil,eventNumber:0,clickCount:1,pressure:1) { self.window.sendEvent(event) }
                }
                reply(true)
            case "edit-menu":
                var entries = [[String:Any]]()
                for top in NSApp.mainMenu?.items ?? [] {
                    for item in top.submenu?.items ?? [] {
                        if let action = item.action { entries.append(["action":NSStringFromSelector(action), "key":item.keyEquivalent, "nil_target":item.target == nil]) }
                    }
                }
                reply(entries)
            case "clipboard-begin":
                guard self.diagnosticClipboard == nil, let text = command["text"] as? String, text.count < 4096 else { reply(false); return }
                let board = NSPasteboard.general
                let beforeCount = board.changeCount
                var snapshot = [[NSPasteboard.PasteboardType:Data]]()
                for item in board.pasteboardItems ?? [] {
                    var values = [NSPasteboard.PasteboardType:Data]()
                    for type in item.types {
                        guard let data = item.data(forType:type) else { reply(false); return }
                        values[type] = data
                    }
                    snapshot.append(values)
                }
                guard board.changeCount == beforeCount else { reply(false); return }
                self.diagnosticClipboard = snapshot
                board.clearContents(); let written = board.setString(text, forType:.string)
                self.diagnosticClipboardCount = board.changeCount
                if !written { _ = self.restoreDiagnosticClipboard() }; reply(written)
            case "clipboard-equals":
                guard self.diagnosticClipboard != nil, let text = command["text"] as? String else { reply(false); return }
                reply(NSPasteboard.general.string(forType:.string) == text)
            case "clipboard-restore": reply(self.restoreDiagnosticClipboard())
            case "edit-key":
                guard let key = command["key"] as? String, ["a","c","v","x","z"].contains(key) else { reply(false); return }
                let changesClipboard = key == "c" || key == "x"
                if changesClipboard {
                    guard self.diagnosticClipboard != nil, self.diagnosticClipboardCount == NSPasteboard.general.changeCount,
                          command["expected"] is String else { reply(false); return }
                }
                let shifted = command["shift"] as? Bool == true
                let flags: NSEvent.ModifierFlags = shifted ? [.command,.shift] : [.command]
                guard let event = NSEvent.keyEvent(with:.keyDown, location:.zero, modifierFlags:flags, timestamp:ProcessInfo.processInfo.systemUptime, windowNumber:self.window.windowNumber, context:nil, characters:shifted ? key.uppercased() : key, charactersIgnoringModifiers:key, isARepeat:false, keyCode:["a":UInt16(0),"c":8,"v":9,"x":7,"z":6][key]!) else { reply(false); return }
                // Enter this app's event queue so AppKit establishes currentEvent and
                // WebKit receives the same native editing gesture as a keyboard event.
                NSApp.postEvent(event, atStart:false)
                if let up = NSEvent.keyEvent(with:.keyUp, location:.zero, modifierFlags:flags, timestamp:ProcessInfo.processInfo.systemUptime, windowNumber:self.window.windowNumber, context:nil, characters:shifted ? key.uppercased() : key, charactersIgnoringModifiers:key, isARepeat:false, keyCode:["a":UInt16(0),"c":8,"v":9,"x":7,"z":6][key]!) { NSApp.postEvent(up, atStart:false) }
                let handled = true
                if self.diagnosticClipboard != nil && (key == "c" || key == "x") {
                    DispatchQueue.main.asyncAfter(deadline:.now()+0.25) {
                        let board = NSPasteboard.general
                        guard board.string(forType:.string) == command["expected"] as? String else {
                            self.diagnosticClipboard = nil; self.diagnosticClipboardCount = nil; reply(false); return
                        }
                        self.diagnosticClipboardCount = board.changeCount; reply(handled)
                    }
                } else { reply(handled) }
            case "javascript": guard let script = command["script"] as? String else { reply(false); return }; self.web.evaluateJavaScript(script) { value,error in reply(error.map { ["error":$0.localizedDescription] } ?? value ?? NSNull()) }
            case "upload-state": if let panel = self.uploadPanel { reply(["visible":panel.isVisible,"windowNumber":panel.windowNumber,"file_count":self.uploadSelector?.table.numberOfSelectedRows ?? 0,"fixture_selected":self.uploadDiagnosticURL != nil,"extension":"xlsx","pending":self.uploadCompletion != nil,"path_recorded":false]) } else { reply(NSNull()) }
            case "upload-directory": if let path = command["path"] as? String { reply(self.diagnosticUploadNavigate(path)) } else { reply(false) }
            case "upload-accept": reply(self.diagnosticUploadAccept())
            case "upload-cancel": if let picker = self.uploadSelector { picker.cancelButton.performClick(nil); reply(true) } else { reply(false) }
            case "upload-snapshot": if let panel = self.uploadPanel, let frame = panel.contentView?.superview, let bitmap = frame.bitmapImageRepForCachingDisplay(in:frame.bounds) { frame.cacheDisplay(in:frame.bounds,to:bitmap); if let png = bitmap.representation(using:.png,properties:[:]) { try? png.write(to:dir.appendingPathComponent("NATIVE-" + id + ".png")); reply(true) } else { reply(false) } } else { reply(false) }
            case "folder-open": self.chooseFolder(id: id, inputId: command["inputId"] as? String ?? "input-root"); reply(true)
            case "folder-accept": if let picker = self.folderSelector { picker.chooseButton.performClick(nil); reply(true) } else { reply(false) }
            case "folder-directory": if let path = command["path"] as? String, let picker = self.folderSelector { reply(picker.navigate(path)) } else { reply(false) }
            case "folder-state": if let picker = self.folderSelector { reply(["visible":picker.panel.isVisible,"windowNumber":picker.panel.windowNumber,"directory":picker.current,"children":picker.children.map{$0.lastPathComponent},"loading":picker.loading,"choose_enabled":picker.chooseButton.isEnabled,"navigation_epoch":picker.navigationEpoch]) } else { reply(NSNull()) }
            case "folder-cancel": if let picker = self.folderSelector { picker.cancelButton.performClick(nil); reply(true) } else { reply(false) }
            case "folder-drop-diagnostic":
                let scope = "native folder URL validation and WK bridge; not a Finder pointer gesture"
                guard let paths = command["paths"] as? [String], paths.allSatisfy({ $0.hasPrefix("/") && $0.utf8.count <= 4096 }) else { self.rejectFolderDrop("DROP_FOLDER_ONLY"); reply(["accepted":false,"scope":scope]); return }
                _ = self.beginFolderDrag(paths.map { URL(fileURLWithPath:$0) },sequence:-1) { context in
                    guard let context = context else { reply(["accepted":false,"scope":scope]); return }
                    func finish() { self.finishFolderDrop(context) { accepted in reply(["accepted":accepted,"scope":scope,"automatic_conversion":false]) } }
                    if let script = command["afterCaptureScript"] as? String {
                        self.web.evaluateJavaScript(script) { _,error in if error == nil { finish() } else { self.endFolderDrag(); reply(["accepted":false,"scope":scope]) } }
                    } else { finish() }
                }
            case "folder-snapshot": if let picker = self.folderSelector, let frame = picker.panel.contentView?.superview, let bitmap = frame.bitmapImageRepForCachingDisplay(in:frame.bounds) { frame.cacheDisplay(in:frame.bounds,to:bitmap); if let png = bitmap.representation(using:.png,properties:[:]) { try? png.write(to:dir.appendingPathComponent("NATIVE-" + id + ".png")); reply(true) } else { reply(false) } } else { reply(false) }
            case "unexpected-exit": self.record("test-unexpected-own-app-exit", ["exit_status":77, "normal_shutdown_protocol":false]); reply(true); Darwin.exit(77)
            case "quit-cancel": if let button = self.activeQuitAlert?.buttons.first { button.performClick(nil); reply(true) } else { reply(false) }
            case "alert-snapshot": if let alert = self.activeQuitAlert, let frame = alert.window.contentView?.superview, let bitmap = frame.bitmapImageRepForCachingDisplay(in:frame.bounds) { frame.cacheDisplay(in:frame.bounds,to:bitmap); if let png = bitmap.representation(using:.png,properties:[:]) { try? png.write(to:dir.appendingPathComponent("NATIVE-" + id + ".png")); reply(true) } else { reply(false) } } else { reply(false) }
            case "quit-confirm": if let alert = self.activeQuitAlert, alert.buttons.count > 1 { alert.buttons[1].performClick(nil); reply(true) } else { reply(false) }
            case "quit": reply(true); RunLoop.main.perform(inModes:[.default,.modalPanel,.eventTracking]) { self.quit() }
            default: reply(false)
            }
        }
        if let t = controlTimer { RunLoop.main.add(t, forMode: .modalPanel); RunLoop.main.add(t, forMode: .eventTracking) }
    }
    func snapshot(_ name: String, done: @escaping () -> Void) {
        guard let dir = evidence else { done(); return }
        if let frame = window.contentView?.superview, let bitmap = frame.bitmapImageRepForCachingDisplay(in: frame.bounds) { frame.cacheDisplay(in: frame.bounds, to: bitmap); if let png = bitmap.representation(using: .png, properties: [:]) { try? png.write(to: dir.appendingPathComponent(name + "-OWN-FRAME.png")); record("own-nsview-frame-snapshot", ["name":name,"scope":"own NSWindow frame-view cache; not OS screenshot; WebKit compositing may be incomplete", "bytes":png.count]) } }
        web.takeSnapshot(with: nil) { image, error in
            if let image = image, let tiff = image.tiffRepresentation, let bitmap = NSBitmapImageRep(data: tiff), let png = bitmap.representation(using: .png, properties: [:]) {
                try? png.write(to: dir.appendingPathComponent(name + ".png")); self.record("own-webview-snapshot", ["name": name, "bytes": png.count, "scope": "own WKWebView pixels; excludes macOS chrome and menu bar"])
            } else { self.record("snapshot-failed", ["error": String(describing: error)]) }
            done()
        }
    }
    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        record("webview-navigation-finished", ["url": webView.url?.absoluteString ?? "about:blank"])
        guard args.contains("--self-test") else { return }
        snapshot("NATIVE-PREP-WINDOW") {
            self.record("native-close-control-before"); self.window.standardWindowButton(.closeButton)?.performClick(nil)
            self.record("native-close-control-after", ["appStillRunning": true, "backendStarted": false])
            DispatchQueue.main.asyncAfter(deadline: .now() + 1) { self.status.menu?.performActionForItem(at: 0); self.record("native-status-menu-reopen", ["sameWindow": true]); self.snapshot("NATIVE-PREP-REOPEN") { DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) { self.quit() } } }
        }
    }
}
// `OmniForge --notify <title> <text>`: shows one local notice as this app, so macOS puts the app's own icon on it.
// Nothing leaves the Mac. Exit 0 only when macOS accepted the notice; any other exit lets the caller use its older path.
final class NoticeHelper: NSObject, UNUserNotificationCenterDelegate, @unchecked Sendable {
    private let lock=NSLock(); private var value:Int32?
    var code:Int32? { lock.lock(); defer { lock.unlock() }; return value }
    func finish(_ code:Int32) { lock.lock(); if value == nil { value=code }; lock.unlock() }
    // Without this answer macOS keeps the banner hidden while OmniForge itself is the front app.
    func userNotificationCenter(_ center:UNUserNotificationCenter,willPresent notification:UNNotification,withCompletionHandler done:@escaping (UNNotificationPresentationOptions)->Void) { done([.banner,.list,.sound]) }
}
if CommandLine.arguments.count > 1, CommandLine.arguments[1] == "--notify" {
    guard CommandLine.arguments.count == 4, Bundle.main.bundleIdentifier != nil else { exit(3) }
    let helper=NoticeHelper(),center=UNUserNotificationCenter.current()
    center.delegate=helper
    let title=String(CommandLine.arguments[2].prefix(80)),text=String(CommandLine.arguments[3].prefix(400))
    center.getNotificationSettings { settings in
        // Already refused in System Settings: answer at once instead of waiting, so the caller's older path is not delayed.
        guard settings.authorizationStatus != .denied else { helper.finish(4); return }
        center.requestAuthorization(options:[.alert,.sound]) { granted,_ in
            guard granted else { helper.finish(4); return }
            let content=UNMutableNotificationContent(); content.title=title; content.body=text; content.sound = .default
            center.add(UNNotificationRequest(identifier:UUID().uuidString,content:content,trigger:nil)) { error in helper.finish(error == nil ? 0 : 5) }
        }
    }
    // The first run waits here while macOS asks the person to allow notices; no answer in time counts as not shown.
    let deadline=Date().addingTimeInterval(8)
    while helper.code == nil && Date() < deadline { RunLoop.main.run(mode:.default,before:Date().addingTimeInterval(0.05)) }
    if helper.code == 0 { RunLoop.main.run(until:Date().addingTimeInterval(1)) } // stay long enough to answer willPresent
    exit(helper.code ?? 3)
}
if let index=CommandLine.arguments.firstIndex(of:"--native-identity-check"),index+2<CommandLine.arguments.count {
    do {
        let configURL=URL(fileURLWithPath:CommandLine.arguments[index+1])
        let decoded=try JSONDecoder().decode(NativeConfig.self,from:Data(contentsOf:configURL))
        let config=try decoded.resolved(resources:configURL.deletingLastPathComponent(),home:NSHomeDirectory())
        let diagnostic=try JSONSerialization.jsonObject(with:Data(contentsOf:URL(fileURLWithPath:CommandLine.arguments[index+2]))) as? [String:Any]
        guard let diagnostic=diagnostic,let payload=diagnostic["payload"] as? [String:Any],let owner=diagnostic["owner"] as? String,let pid=diagnostic["backend_pid"] as? Int,let parent=diagnostic["parent_pid"] as? Int else { throw PortableConfigError("NATIVE_IDENTITY_DIAGNOSTIC_INVALID") }
        let checks=NativeStatusIdentity.checks(payload,config:config,owner:owner,backendPID:pid,parentPID:parent)
        var result:[String:Any]=["schema":"omniforge.native-identity-check.v1","valid":checks.values.allSatisfy{$0},"checks":checks,"child_started":false]
        if CommandLine.arguments.contains("--path-diagnostics") {
            var paths=[String:Any]()
            for (key,configured) in ["state_project_root":config.state_project_root,"state_root":config.state_root,"synthetic_input_root":config.synthetic_input_root] {
                let received=payload[key] as? String ?? ""
                paths[key]=["raw_config_matches":received==configured,"config_utf8_bytes":configured.utf8.count,"received_utf8_bytes":received.utf8.count,"config_sha256":PortablePayloadVerifier.hex(Data(SHA256.hash(data:Data(configured.utf8)))),"received_sha256":PortablePayloadVerifier.hex(Data(SHA256.hash(data:Data(received.utf8))))]
            }
            result["path_diagnostics"]=paths
        }
        let bytes=try JSONSerialization.data(withJSONObject:result,options:.sortedKeys)
        FileHandle.standardOutput.write(bytes);FileHandle.standardOutput.write(Data([10]));exit(checks.values.allSatisfy{$0} ? 0 : 2)
    } catch { FileHandle.standardOutput.write(Data("{\"valid\":false,\"error\":\"NATIVE_IDENTITY_DIAGNOSTIC_INVALID\",\"child_started\":false}\n".utf8));exit(2) }
}
if let index=CommandLine.arguments.firstIndex(of:"--portable-payload-check"),index+1<CommandLine.arguments.count {
    do {
        let value=try JSONDecoder().decode(NativeConfig.self,from:Data(contentsOf:URL(fileURLWithPath:CommandLine.arguments[index+1])))
        let resolved=try value.resolved(resources:Bundle.main.resourceURL!,home:NSHomeDirectory())
        var result=try PortablePayloadVerifier.verify(resolved,resources:Bundle.main.resourceURL!)
        result["valid"]=true;result["schema"]="omniforge.native-payload-check.v1"
        let bytes=try JSONSerialization.data(withJSONObject:result,options:.sortedKeys)
        FileHandle.standardOutput.write(bytes);FileHandle.standardOutput.write(Data([10]));exit(0)
    } catch {
        let result:[String:Any]=["schema":"omniforge.native-payload-check.v1","valid":false,"error":(error as? PortableConfigError)?.code ?? "PORTABLE_PAYLOAD_CHANGED","child_started":false]
        if let bytes=try? JSONSerialization.data(withJSONObject:result,options:.sortedKeys) { FileHandle.standardOutput.write(bytes);FileHandle.standardOutput.write(Data([10])) };exit(2)
    }
}
if let index=CommandLine.arguments.firstIndex(of:"--portable-config-check"), index+1<CommandLine.arguments.count {
    do {
        let value=try JSONDecoder().decode(NativeConfig.self,from:Data(contentsOf:URL(fileURLWithPath:CommandLine.arguments[index+1])))
        let resolved=try value.resolved(resources:Bundle.main.resourceURL!,home:NSHomeDirectory())
        let result:[String:Any]=["schema":"omniforge.native-config-check.v1","valid":true,"portable":resolved.portable,"python":resolved.python,"candidate_root":resolved.candidate_root,"state_project_root":resolved.state_project_root,"state_root":resolved.state_root,"synthetic_input_root":resolved.synthetic_input_root,"download_calls":0,"backend_started":false]
        let data=try JSONSerialization.data(withJSONObject:result,options:[.sortedKeys]);FileHandle.standardOutput.write(data);FileHandle.standardOutput.write(Data([10]));exit(0)
    } catch {
        let code=(error as? PortableConfigError)?.code ?? "PORTABLE_CONFIG_PATH_INVALID"
        var result:[String:Any]=["schema":"omniforge.native-config-check.v1","valid":false,"error":code,"backend_started":false]
        if CommandLine.arguments.contains("--config-diagnostic-paths"),let path=(error as? PortableConfigError)?.diagnosticPath { result["diagnostic_path"]=path }
        let data=try! JSONSerialization.data(withJSONObject:result,options:[.sortedKeys]);FileHandle.standardOutput.write(data);FileHandle.standardOutput.write(Data([10]));exit(2)
    }
}
let application = NSApplication.shared
let delegate = AppDelegate()
application.delegate = delegate
application.run()
