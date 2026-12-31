#import <Cocoa/Cocoa.h>
#import <WebKit/WebKit.h>
#include <signal.h>
#include <unistd.h>

static int exitCode = 0;

@interface Shiying : NSObject <NSApplicationDelegate, WKNavigationDelegate, WKUIDelegate, WKScriptMessageHandler>
@property(nonatomic,strong) NSWindow *window;
@property(nonatomic,strong) WKWebView *web;
@property(nonatomic,strong) NSProgressIndicator *spinner;
@property(nonatomic,strong) NSTask *engine;
@property(nonatomic,strong) NSPipe *control;
@property(nonatomic,strong) NSURL *home;
@property(nonatomic,copy) NSString *testRoot;
@property(nonatomic) BOOL quitting;
@property(nonatomic) BOOL ready;
@end

@implementation Shiying

- (void)makeMenus {
    NSMenu *bar = [NSMenu new];
    NSMenuItem *item = [bar addItemWithTitle:@"" action:nil keyEquivalent:@""];
    NSMenu *menu = [[NSMenu alloc] initWithTitle:@"拾影"];
    item.submenu = menu;
    [menu addItemWithTitle:@"关于拾影" action:@selector(orderFrontStandardAboutPanel:) keyEquivalent:@""];
    [menu addItem:[NSMenuItem separatorItem]];
    [menu addItemWithTitle:@"隐藏拾影" action:@selector(hide:) keyEquivalent:@"h"];
    [menu addItemWithTitle:@"退出拾影" action:@selector(terminate:) keyEquivalent:@"q"];
    item = [bar addItemWithTitle:@"编辑" action:nil keyEquivalent:@""];
    menu = [[NSMenu alloc] initWithTitle:@"编辑"];
    item.submenu = menu;
    [menu addItemWithTitle:@"撤销" action:@selector(undo:) keyEquivalent:@"z"];
    [menu addItemWithTitle:@"重做" action:@selector(redo:) keyEquivalent:@"Z"];
    [menu addItem:[NSMenuItem separatorItem]];
    [menu addItemWithTitle:@"剪切" action:@selector(cut:) keyEquivalent:@"x"];
    [menu addItemWithTitle:@"复制" action:@selector(copy:) keyEquivalent:@"c"];
    [menu addItemWithTitle:@"粘贴" action:@selector(paste:) keyEquivalent:@"v"];
    [menu addItemWithTitle:@"全选" action:@selector(selectAll:) keyEquivalent:@"a"];
    item = [bar addItemWithTitle:@"窗口" action:nil keyEquivalent:@""];
    menu = [[NSMenu alloc] initWithTitle:@"窗口"];
    item.submenu = menu;
    [menu addItemWithTitle:@"最小化" action:@selector(performMiniaturize:) keyEquivalent:@"m"];
    [menu addItemWithTitle:@"缩放" action:@selector(performZoom:) keyEquivalent:@""];
    [menu addItemWithTitle:@"关闭窗口" action:@selector(performClose:) keyEquivalent:@"w"];
    NSApp.mainMenu = bar;
    NSApp.windowsMenu = menu;
}

- (void)fail:(NSString *)message {
    if (self.quitting) return;
    self.quitting = YES;
    exitCode = 1;
    if (self.testRoot) {
        fprintf(stderr, "Shiying failed: %s\n", message.UTF8String);
    } else {
        NSAlert *alert = [NSAlert new];
        alert.messageText = @"拾影无法启动";
        alert.informativeText = message;
        [alert addButtonWithTitle:@"退出"];
        [alert runModal];
    }
    [NSApp terminate:nil];
}

- (void)applicationDidFinishLaunching:(NSNotification *)notification {
    [self makeMenus];
    NSRect visible = NSScreen.mainScreen.visibleFrame;
    NSRect content = NSMakeRect(0, 0, MIN(1220, visible.size.width - 56), MIN(915, visible.size.height - 65));
    self.window = [[NSWindow alloc] initWithContentRect:content
        styleMask:(NSWindowStyleMaskTitled | NSWindowStyleMaskClosable | NSWindowStyleMaskMiniaturizable |
                   NSWindowStyleMaskResizable) backing:NSBackingStoreBuffered defer:NO];
    self.window.title = @"拾影";
    self.window.minSize = NSMakeSize(800, 580);
    self.window.releasedWhenClosed = NO;
    [self.window center];
    if (!self.testRoot) [self.window setFrameAutosaveName:@"ShiyingMainWindow"];
    WKWebViewConfiguration *config = [WKWebViewConfiguration new];
    config.websiteDataStore = WKWebsiteDataStore.nonPersistentDataStore;
    [config.userContentController addScriptMessageHandler:self name:@"chooseFolder"];
    [config.userContentController addScriptMessageHandler:self name:@"paste"];
    self.web = [[WKWebView alloc] initWithFrame:self.window.contentView.bounds configuration:config];
    self.web.autoresizingMask = NSViewWidthSizable | NSViewHeightSizable;
    self.web.navigationDelegate = self;
    self.web.UIDelegate = self;
    [self.window.contentView addSubview:self.web];
    NSRect bounds = self.web.bounds;
    self.spinner = [[NSProgressIndicator alloc] initWithFrame:NSMakeRect(NSMidX(bounds)-16, NSMidY(bounds)-16, 32, 32)];
    self.spinner.style = NSProgressIndicatorStyleSpinning;
    self.spinner.autoresizingMask = NSViewMinXMargin | NSViewMaxXMargin | NSViewMinYMargin | NSViewMaxYMargin;
    [self.window.contentView addSubview:self.spinner];
    [self.spinner startAnimation:nil];
    if (!self.testRoot) {
        [self.window makeKeyAndOrderFront:nil];
        [NSApp activateIgnoringOtherApps:YES];
    }
    [self launchEngine];
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 45 * NSEC_PER_SEC), dispatch_get_main_queue(), ^{
        if (!self.ready && !self.quitting) [self fail:@"本机服务未能及时响应。请确认应用完整，且下载目录可写。"];
    });
}

- (void)launchEngine {
    NSURL *root = [NSBundle.mainBundle.resourceURL URLByAppendingPathComponent:@"app"];
    self.engine = [NSTask new];
    self.engine.executableURL = [root URLByAppendingPathComponent:@"runtime/python/bin/python3.12"];
    self.engine.currentDirectoryURL = root;
    NSMutableArray *args = [@[@"-E", @"-s", @"-B", @"-u", @"-X", @"utf8",
                            [root URLByAppendingPathComponent:@"server.py"].path, @"--desktop"] mutableCopy];
    if (self.testRoot) {
        [args addObjectsFromArray:@[@"--data-dir", [self.testRoot stringByAppendingPathComponent:@"prefs"],
                                    @"--downloads", [self.testRoot stringByAppendingPathComponent:@"Downloads/拾影"]]];
    }
    self.engine.arguments = args;
    self.control = [NSPipe pipe];
    self.engine.standardInput = self.control;
    NSPipe *output = [NSPipe pipe];
    self.engine.standardOutput = output;
    self.engine.standardError = self.testRoot ? NSFileHandle.fileHandleWithStandardError : NSFileHandle.fileHandleWithNullDevice;
    __weak Shiying *weak = self;
    self.engine.terminationHandler = ^(NSTask *task) {
        dispatch_async(dispatch_get_main_queue(), ^{
            Shiying *owner = weak;
            if (owner && !owner.quitting) [owner fail:@"本机下载引擎已停止。请检查安装包是否完整，重新打开拾影。"];
        });
    };
    NSError *error = nil;
    if (![self.engine launchAndReturnError:&error]) {
        [self fail:error.localizedDescription ?: @"启动下载引擎失败，请重新安装。"];
        return;
    }
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{
        NSData *data = output.fileHandleForReading.availableData;
        NSString *answer = [[NSString alloc] initWithData:data encoding:NSUTF8StringEncoding];
        NSString *first = [answer componentsSeparatedByCharactersInSet:NSCharacterSet.newlineCharacterSet].firstObject;
        dispatch_async(dispatch_get_main_queue(), ^{
            if (self.quitting) return;
            NSURL *url = first.length ? [NSURL URLWithString:first] : nil;
            if (![url.scheme isEqualToString:@"http"] || ![url.host isEqualToString:@"127.0.0.1"] ||
                url.port.integerValue < 1 || url.port.integerValue > 65535 || url.user || url.password) {
                [self fail:@"没有收到有效的本机地址。请检查下载目录权限后重试。"];
                return;
            }
            self.home = url;
            [self.web loadRequest:[NSURLRequest requestWithURL:url cachePolicy:NSURLRequestReloadIgnoringLocalCacheData timeoutInterval:20]];
        });
    });
}

- (BOOL)isLocal:(NSURL *)url {
    return self.home && [url.scheme isEqual:self.home.scheme] && [url.host isEqual:self.home.host]
        && [url.port isEqual:self.home.port] && !url.user && !url.password;
}

- (void)webView:(WKWebView *)webView decidePolicyForNavigationAction:(WKNavigationAction *)action
    decisionHandler:(void (^)(WKNavigationActionPolicy))decisionHandler {
    NSURL *url = action.request.URL;
    BOOL local = [self isLocal:url] && (url.path.length == 0 || [url.path isEqualToString:@"/"]);
    decisionHandler(local ? WKNavigationActionPolicyAllow : WKNavigationActionPolicyCancel);
}

- (void)webView:(WKWebView *)webView didFailProvisionalNavigation:(WKNavigation *)navigation withError:(NSError *)error {
    if (error.code != NSURLErrorCancelled) [self fail:error.localizedDescription];
}

- (void)webView:(WKWebView *)webView didFinishNavigation:(WKNavigation *)navigation {
    [self.spinner stopAnimation:nil];
    [self.spinner removeFromSuperview];
    [self verifyReady];
}

- (void)verifyReady {
    if (self.quitting) return;
    [self.web evaluateJavaScript:
        @"Boolean(document.querySelector('#engine-state.online') && info?.desktop && info?.ffmpeg && "
         "info?.node && info?.extractors > 0 && document.querySelector('#submit-button'))"
        completionHandler:^(id result, NSError *error) {
            if (self.quitting) return;
            if (error) { [self fail:error.localizedDescription]; return; }
            if ([result boolValue]) {
                self.ready = YES;
                if (self.testRoot) {
                    puts("Shiying WKWebView OK: local service, desktop, FFmpeg, Node, extractors, UI.");
                    fflush(stdout);
                    self.quitting = YES;
                    [NSApp terminate:nil];
                }
            } else {
                dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 250 * NSEC_PER_MSEC),
                               dispatch_get_main_queue(), ^{ [self verifyReady]; });
            }
        }];
}

- (void)webView:(WKWebView *)webView runOpenPanelWithParameters:(WKOpenPanelParameters *)parameters
   initiatedByFrame:(WKFrameInfo *)frame completionHandler:(void (^)(NSArray<NSURL *> *))completionHandler {
    if (!frame.mainFrame || ![self isLocal:webView.URL]) { completionHandler(nil); return; }
    NSOpenPanel *panel = [NSOpenPanel openPanel];
    panel.canChooseDirectories = NO;
    panel.canChooseFiles = YES;
    panel.allowsMultipleSelection = NO;
    [panel beginSheetModalForWindow:self.window completionHandler:^(NSModalResponse response) {
        completionHandler(response == NSModalResponseOK ? panel.URLs : nil);
    }];
}

- (void)userContentController:(WKUserContentController *)controller didReceiveScriptMessage:(WKScriptMessage *)message {
    if (!message.frameInfo.mainFrame || ![self isLocal:self.web.URL] ||
        ![self isLocal:message.frameInfo.request.URL]) return;
    if ([message.name isEqual:@"paste"] && [message.body isEqual:@"paste"]) {
        NSString *text = [NSPasteboard.generalPasteboard stringForType:NSPasteboardTypeString] ?: @"";
        [self.web callAsyncJavaScript:@"if (value) addText(value); else toast('剪贴板中没有文字。');"
            arguments:@{@"value":text} inFrame:nil inContentWorld:WKContentWorld.pageWorld completionHandler:nil];
    } else if ([message.name isEqual:@"chooseFolder"] && [message.body isEqual:@"folder"]) {
        NSOpenPanel *panel = [NSOpenPanel openPanel];
        panel.title = @"选择下载目录";
        panel.prompt = @"选择";
        panel.canChooseDirectories = YES;
        panel.canChooseFiles = NO;
        panel.canCreateDirectories = YES;
        panel.allowsMultipleSelection = NO;
        [panel beginSheetModalForWindow:self.window completionHandler:^(NSModalResponse result) {
            if (result == NSModalResponseOK && panel.URL.path) {
                [self.web callAsyncJavaScript:@"selectedDirectory(folder);" arguments:@{@"folder":panel.URL.path}
                    inFrame:nil inContentWorld:WKContentWorld.pageWorld completionHandler:nil];
            }
        }];
    }
}

- (BOOL)applicationShouldTerminateAfterLastWindowClosed:(NSApplication *)sender { return YES; }

- (void)applicationWillTerminate:(NSNotification *)notification {
    self.quitting = YES;
    [self.control.fileHandleForWriting closeFile];
    for (int i = 0; i < 95 && self.engine.running; i++) usleep(20000);
    if (self.engine.running) {
        pid_t pid = self.engine.processIdentifier;
        if (pid > 1) kill(getpgid(pid) == pid ? -pid : pid, SIGKILL);
    }
}
@end

int main(int argc, const char *argv[]) {
    @autoreleasepool {
        NSApplication *app = NSApplication.sharedApplication;
        Shiying *delegate = [Shiying new];
        if (argc == 3 && !strcmp(argv[1], "--smoke-test")) {
            delegate.testRoot = [NSString stringWithUTF8String:argv[2]];
        }
        [app setActivationPolicy:delegate.testRoot ? NSApplicationActivationPolicyAccessory : NSApplicationActivationPolicyRegular];
        app.delegate = delegate;
        [app run];
    }
    return exitCode;
}
