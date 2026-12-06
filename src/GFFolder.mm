#import <UIKit/UIKit.h>
#import <QuartzCore/QuartzCore.h>
#import <objc/runtime.h>
#import <objc/message.h>
#import <notify.h>
#import <unistd.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#import "GFFolderIPC.h"
#include "GFFolderSlots.h"
static bool GFUsedSlots[GF_FOLDER_MAX_SLOTS] = {};

// No private SpringBoard selectors are invoked. Private CAFilter/CABackdropLayer
// ABI and keys are taken verbatim from the pinned 0.1.25 source.
static char GFBindingKey, GFLifecycleKey, GFMaterialBindingKey, GFLayerBindingKey;
@class GFFolderBinding;
static void GFRefresh(UIView *view);
static void GFRestore(GFFolderBinding *binding);
static void GFTickAll(void);
static uint64_t GFReadyState(void);
static BOOL GFEnabled(void);
static NSHashTable<UIView *> *GFSeen(void);

// Only the uniquely identified native layer is edited. UIKit retains ownership
// of its geometry, mask, corner treatment, opacity, animations and hit testing.
static BOOL GFApply(GFFolderBinding *binding,NSString *name,BOOL probe);
static void GFInstallLayerHook(void);
static BOOL GFNativeUpdating(UIView *owner);

@interface GFFolderBinding : NSObject
@property(nonatomic) uint32_t slot;
@property(nonatomic) int token;
@property(nonatomic) uint64_t packed;
@property(nonatomic) BOOL variant;
@property(nonatomic) BOOL active;
@property(nonatomic,weak) UIView *owner;
@property(nonatomic,weak) UIView *material;
@property(nonatomic,weak) CALayer *backdrop;
@property(nonatomic,copy) NSString *filterName;
@property(nonatomic,copy) NSArray *originalFilters;
@property(nonatomic,strong) id originalScale;
@property(nonatomic,strong) id originalEnabled;
@property(nonatomic,copy) NSDictionary<NSString *,id> *originalConfiguration;
@property(nonatomic) BOOL probe;
@property(nonatomic) BOOL applying;
@end
@interface GFWeakBinding : NSObject
@property(nonatomic,weak) GFFolderBinding *binding;
@end
@implementation GFWeakBinding
@end
static GFFolderBinding *GFAssociatedBinding(id object,const void *key) {
    return ((GFWeakBinding *)objc_getAssociatedObject(object,key)).binding;
}
static void GFSetWeakBinding(id object,const void *key,GFFolderBinding *binding) {
    if (!object) return;
    GFWeakBinding *box = binding ? [GFWeakBinding new] : nil;
    box.binding = binding;
    objc_setAssociatedObject(object,key,box,OBJC_ASSOCIATION_RETAIN_NONATOMIC);
}
static NSArray<NSString *> *GFConfigurationKeys(void) {
    return @[@"scale",@"enabled",@"groupName",@"groupNamespace",
             @"layerUsesCoreImageFilters",@"windowServerAware"];
}
static NSDictionary *GFCopyConfiguration(CALayer *layer) {
    NSMutableDictionary *out = [NSMutableDictionary dictionary];
    for (NSString *key in GFConfigurationKeys()) {
        @try { out[key] = [layer valueForKey:key] ?: NSNull.null; }
        @catch (__unused NSException *exception) {}
    }
    return out;
}
static void GFRestoreConfiguration(CALayer *layer, NSDictionary *configuration) {
    for (NSString *key in configuration) {
        @try { id value=configuration[key]; [layer setValue:value==NSNull.null?nil:value forKey:key]; }
        @catch (__unused NSException *exception) {}
    }
}
@implementation GFFolderBinding
- (void)dealloc {
    int token = _token; uint32_t slot = _slot;
    CALayer *layer = _backdrop;
    NSArray *filters = _originalFilters;
    NSDictionary *configuration = _originalConfiguration;
    BOOL restore = _active;
    void (^cleanup)(void) = ^{
        [CATransaction begin];
        [CATransaction setDisableActions:YES];
        [CATransaction setCompletionBlock:^{
            dispatch_async(dispatch_get_main_queue(),^{
                GFFolderReleaseSlot(GFUsedSlots, GF_FOLDER_MAX_SLOTS, slot);
            });
        }];
        if (token >= 0) {
            notify_set_state(token,0);
            char name[128];
            snprintf(name,sizeof(name),GF_FOLDER_STATE_SLOT_PREFIX "%u",slot);
            notify_post(name); notify_cancel(token);
        }
        // Do not undo a newer owner's replacement if destruction was deferred.
        if (restore && layer && !GFAssociatedBinding(layer,&GFLayerBindingKey)) {
            @try {
                layer.filters = filters;
                GFRestoreConfiguration(layer,configuration);
            } @catch (__unused NSException *exception) {}
        }
        [CATransaction commit];
    };
    if ([NSThread isMainThread]) cleanup();
    else dispatch_async(dispatch_get_main_queue(),cleanup);
}
@end
static BOOL GFApply(GFFolderBinding *binding,NSString *name,BOOL probe) {
    CALayer *layer = binding.backdrop;
    if (!layer || binding.applying || !name) return NO;
    binding.applying = YES;
    BOOL success = NO;
    [CATransaction begin]; [CATransaction setDisableActions:YES];
    @try {
        // The cache is not proof: UIKit can replace the filter or disable it.
        [layer setValue:@YES forKey:@"enabled"];
        [layer setValue:@1 forKey:@"scale"];
        [layer setValue:@NO forKey:@"layerUsesCoreImageFilters"];
        [layer setValue:@NO forKey:@"windowServerAware"];
        [layer setValue:[NSString stringWithFormat:@"com.ning.glassfolder.p%d.slot%u",getpid(),binding.slot] forKey:@"groupName"];
        [layer setValue:@"com.ning.glassfolder.glass" forKey:@"groupNamespace"];
        NSArray *filters = layer.filters;
        id current = filters.count == 1 ? filters.firstObject : nil;
        SEL type = NSSelectorFromString(@"type");
        BOOL matches = binding.probe==probe && [current respondsToSelector:type] &&
            [((id(*)(id,SEL))objc_msgSend)(current,type) isEqualToString:name];
        if (!matches) {
            Class cls = NSClassFromString(@"CAFilter");
            SEL selector = NSSelectorFromString(@"filterWithType:");
            id filter = [cls respondsToSelector:selector] ?
                ((id(*)(id,SEL,id))objc_msgSend)(cls,selector,name) : nil;
            if (filter) {
                if (probe) [filter setValue:@0.01 forKey:@"inputRadius"];
                layer.filters = @[filter]; matches = YES;
            }
        }
        if (matches) { binding.filterName = name; binding.probe = probe; binding.active = YES; success = YES; }
    } @catch (__unused NSException *exception) {}
    @finally { [CATransaction commit]; binding.applying = NO; }
    return success;
}
// Never swizzle CALayer's inherited setter. Add an owned CABackdropLayer entry.
static IMP GFOriginalFilters;
static BOOL GFHasOwnFilters(NSArray *filters) {
    if (filters.count != 1) return NO;
    @try {
        id type=[filters.firstObject valueForKey:@"type"];
        return [type isKindOfClass:NSString.class] && [type hasPrefix:@GF_FOLDER_FILTER_PREFIX];
    } @catch (__unused NSException *exception) { return NO; }
}
static void GFSetFilters(CALayer *layer,SEL command,NSArray *filters) {
    ((void(*)(id,SEL,id))GFOriginalFilters)(layer,command,filters);
    GFFolderBinding *binding = GFAssociatedBinding(layer,&GFLayerBindingKey);
    if (!binding.active || binding.applying || binding.backdrop != layer) return;
    if (!GFHasOwnFilters(filters)) binding.originalFilters = filters;
    if (GFNativeUpdating(binding.owner)) return;
    // Stay on this native layer even during a hidden/transition transaction.
    if (NSThread.isMainThread) GFApply(binding,binding.filterName,binding.probe);
    else {
        __weak GFFolderBinding *weakBinding=binding;
        dispatch_async(dispatch_get_main_queue(), ^{
            GFFolderBinding *live=weakBinding;
            if (live.active && GFAssociatedBinding(live.backdrop,&GFLayerBindingKey)==live)
                GFApply(live,live.filterName,live.probe);
        });
    }
}
static void GFInstallLayerHook(void) {
    static BOOL installed = NO;
    if (installed) return;
    Class cls = NSClassFromString(@"CABackdropLayer");
    SEL selector = @selector(setFilters:);
    Method method = class_getInstanceMethod(cls,selector);
    if (!cls || cls == CALayer.class || !method || method_getNumberOfArguments(method) != 3) return;
    char type[32]; method_getReturnType(method,type,sizeof(type));
    if (strcmp(type,"v")) return;
    method_getArgumentType(method,2,type,sizeof(type)); if (type[0] != '@') return;
    class_addMethod(cls,selector,method_getImplementation(method),method_getTypeEncoding(method));
    unsigned count = 0; Method *owned = class_copyMethodList(cls,&count); Method local = NULL;
    for (unsigned i=0;i<count;++i) if (method_getName(owned[i]) == selector) local = owned[i];
    free(owned);
    if (!local) return;
    GFOriginalFilters = method_setImplementation(local,(IMP)GFSetFilters); installed = YES;
}

// Separate from render ownership: transient absence retains the native layer
// replacement and only queues bounded work until a real lifecycle event arrives.
@interface GFFolderLifecycle : NSObject
@property(nonatomic,weak) UIView *owner;
@property(nonatomic) NSUInteger generation;
@property(nonatomic) NSUInteger attempts;
@property(nonatomic) CFTimeInterval deadline;
@property(nonatomic) BOOL pending;
@property(nonatomic) BOOL scheduled;
@property(nonatomic) BOOL refreshing;
@property(nonatomic) NSUInteger nativeDepth;
@end
@implementation GFFolderLifecycle
@end
static GFFolderLifecycle *GFLifecycle(UIView *view) {
    GFFolderLifecycle *state = objc_getAssociatedObject(view,&GFLifecycleKey);
    if (!state) {
        state = [GFFolderLifecycle new]; state.owner = view;
        objc_setAssociatedObject(view,&GFLifecycleKey,state,OBJC_ASSOCIATION_RETAIN_NONATOMIC);
    }
    return state;
}
static BOOL GFNativeUpdating(UIView *owner) {
    return owner && ((GFFolderLifecycle *)objc_getAssociatedObject(owner,&GFLifecycleKey)).nativeDepth>0;
}
static void GFCancelRetry(GFFolderLifecycle *state) {
    ++state.generation; state.pending = NO; state.scheduled = NO;
    state.attempts = 0; state.deadline = 0;
}
static void GFQueueRetry(GFFolderLifecycle *state) {
    if (state.scheduled || !state.pending || state.attempts >= 16 ||
        CACurrentMediaTime() >= state.deadline) return;
    state.scheduled = YES;
    NSUInteger generation = state.generation;
    __weak GFFolderLifecycle *weakState = state;
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW,125 * NSEC_PER_MSEC),dispatch_get_main_queue(),^{
        GFFolderLifecycle *live = weakState;
        UIView *owner = live.owner;
        if (!owner || !live.pending || live.generation != generation ||
            objc_getAssociatedObject(owner,&GFLifecycleKey) != live) return;
        live.scheduled = NO;
        if (live.attempts >= 16 || CACurrentMediaTime() > live.deadline) return;
        ++live.attempts;
        GFRefresh(owner);
    });
}
static void GFDefer(UIView *view,GFFolderBinding *binding) {
    GFFolderLifecycle *state = GFLifecycle(view);
    (void)binding; // transient absence never relinquishes an existing native-layer replacement.
    if (!view.window) return;
    if (!state.pending) {
        state.pending = YES; state.attempts = 0;
        state.deadline = CACurrentMediaTime() + 2.0;
    }
    GFQueueRetry(state);
}

static NSHashTable<UIView *> *GFSeen(void) {
    static NSHashTable *seen;
    static dispatch_once_t once;
    dispatch_once(&once, ^{ seen = [NSHashTable weakObjectsHashTable]; });
    return seen;
}
static BOOL GFPreferencesLoaded = NO;
static BOOL GFEnabledCache = YES;
static BOOL GFEnabled(void) {
    if (!GFPreferencesLoaded) {
        CFPropertyListRef v = CFPreferencesCopyAppValue(CFSTR("Enabled"), CFSTR(GF_FOLDER_PREFS_DOMAIN));
        GFEnabledCache = !v || CFGetTypeID(v) != CFBooleanGetTypeID() || CFBooleanGetValue((CFBooleanRef)v);
        if (v) CFRelease(v);
        GFPreferencesLoaded = YES;
    }
    return GFEnabledCache;
}
static uint64_t GFReadyState(void) {
    static int token = -1;
    static BOOL cached = NO;
    static uint64_t previous = 0;
    if (token < 0 && notify_register_check(GF_FOLDER_BACKBOARD_READY_STATE,&token) != NOTIFY_STATUS_OK) return 0;
    int changed = 0;
    if (cached && previous && notify_check(token,&changed) == NOTIFY_STATUS_OK && !changed) return previous;
    uint64_t state = 0;
    cached = notify_get_state(token,&state) == NOTIFY_STATUS_OK;
    previous = cached ? state : 0;
    return previous;
}
static UIView *GFMaterial(UIView *view) {
    Class material = NSClassFromString(@"MTMaterialView");
    if (!material) return nil;
    // Deliberately no recursive search: do not capture minigrids, scroll content,
    // or the full-screen SBFolderControllerBackgroundView material.
    UIView *found = nil;
    for (UIView *child in view.subviews) {
        if ([child isKindOfClass:material]) {
            if (found) return nil; // ambiguous hierarchy: retain native material
            found = child;
        }
    }
    return found;
}
static CGFloat GFNativeRadius(UIView *target, UIView *material) {
    CGFloat radius = material.layer.cornerRadius;
    // Scale ancestor radius into the material's coordinate space. Only accept
    // ancestors whose rect matches the material, never a full-screen scrim.
    for (UIView *v = target; v && v != target.superview.superview; v = v.superview) {
        if (v.layer.cornerRadius <= 0 || !v.clipsToBounds) continue;
        CGRect r = [v convertRect:v.bounds toView:material];
        if (fabs(r.origin.x) <= 1 && fabs(r.origin.y) <= 1 &&
            fabs(r.size.width-material.bounds.size.width) <= 1 &&
            fabs(r.size.height-material.bounds.size.height) <= 1) {
            CGFloat scale = v.bounds.size.width > 0 ? r.size.width/v.bounds.size.width : 1;
            radius = MAX(radius,v.layer.cornerRadius*scale);
        }
    }
    return MIN(radius, MIN(material.bounds.size.width,material.bounds.size.height)*0.5);
}
static CALayer *GFNativeBackdrop(UIView *material) {
    Class backdrop=NSClassFromString(@"CABackdropLayer");
    if (!material || !backdrop) return nil;
    CALayer *__unsafe_unretained queue[64]; unsigned depths[64];
    unsigned head=0,tail=1; queue[0]=material.layer; depths[0]=0;
    CALayer *found=nil;
    while (head<tail) {
        CALayer *layer=queue[head]; unsigned depth=depths[head++];
        if ([layer isKindOfClass:backdrop]) {
            if (found) return nil;
            found=layer; continue; // never search inside a renderable backdrop
        }
        NSArray<CALayer *> *children=layer.sublayers;
        if (depth>=6 && children.count) return nil;
        for (CALayer *child in children) {
            if (tail>=64) return nil;
            queue[tail]=child; depths[tail++]=depth+1;
        }
    }
    return found;
}
static void GFRestore(GFFolderBinding *binding) {
    if (!binding) return;
    CALayer *layer=binding.backdrop;
    BOOL owns=GFAssociatedBinding(layer,&GFLayerBindingKey)==binding;
    binding.applying=YES;
    if (owns) {
        GFSetWeakBinding(layer,&GFLayerBindingKey,nil);
        if (binding.active) {
            [CATransaction begin]; [CATransaction setDisableActions:YES];
            @try { layer.filters=binding.originalFilters; GFRestoreConfiguration(layer,binding.originalConfiguration); }
            @catch (__unused NSException *exception) {}
            [CATransaction commit];
        }
    }
    if (GFAssociatedBinding(binding.material,&GFMaterialBindingKey)==binding)
        GFSetWeakBinding(binding.material,&GFMaterialBindingKey,nil);
    binding.active=NO; binding.applying=NO;
    if (binding.packed && binding.token>=0) {
        notify_set_state(binding.token,0);
        char name[128]; snprintf(name,sizeof(name),GF_FOLDER_STATE_SLOT_PREFIX "%u",binding.slot);
        notify_post(name);
    }
    binding.packed=0;
    UIView *owner=binding.owner;
    if (owner && objc_getAssociatedObject(owner,&GFBindingKey)==binding)
        objc_setAssociatedObject(owner,&GFBindingKey,nil,OBJC_ASSOCIATION_RETAIN_NONATOMIC);
}
static void GFRefreshBody(UIView *view);
static void GFRefresh(UIView *view) {
    if (![NSThread isMainThread] || !view) return;
    GFFolderLifecycle *state = GFLifecycle(view);
    if (state.refreshing || state.nativeDepth) return;
    state.refreshing = YES;
    @try { GFRefreshBody(view); }
    @finally { state.refreshing = NO; }
}
static void GFRefreshBody(UIView *view) {
    [GFSeen() addObject:view];
    GFFolderBinding *binding=objc_getAssociatedObject(view,&GFBindingKey);
    if (!GFEnabled()) { GFCancelRetry(GFLifecycle(view)); GFRestore(binding); return; }
    uint64_t ready=GFReadyState();
    // Readiness is only an admission check. A temporary notify read failure
    // cannot undo a replacement which was already successfully installed.
    if (ready!=GF_FOLDER_READY_IDENTITY_HOOKED && ready!=GF_FOLDER_READY_PROBE_FALLBACK) {
        if (!binding.active) GFDefer(view,binding);
        return;
    }
    if (!view.window) {
        if (binding.active) GFApply(binding,binding.filterName,binding.probe);
        return; // keep the same native layer throughout window transitions
    }
    UIView *material=GFMaterial(view);
    if (!material || CGRectIsEmpty(material.bounds)) { GFDefer(view,binding); return; }
    CALayer *layer=GFNativeBackdrop(material);
    if (!layer || CGRectIsEmpty(layer.bounds)) { GFDefer(view,binding); return; }
    if (binding && (binding.material!=material || binding.backdrop!=layer)) {
        GFRestore(binding); binding=nil;
    }
    CGFloat radius=layer.cornerRadius;
    if (radius<=0) radius=GFNativeRadius(view,material);
    // The original native mask remains in place; zero is valid for a square
    // source and must not force a guessed radius or detach an existing binding.
    if (!isfinite(radius) || radius<0) { GFDefer(view,binding); return; }
    CGFloat width=layer.bounds.size.width,height=layer.bounds.size.height;
    radius=MIN(radius,MIN(width,height)*0.5);
    if (!binding) {
        int slot=GFFolderAcquireSlot(GFUsedSlots,GF_FOLDER_MAX_SLOTS);
        if (slot<0) return;
        binding=[GFFolderBinding new]; binding.slot=(uint32_t)slot; binding.token=-1;
        char name[128]; snprintf(name,sizeof(name),GF_FOLDER_STATE_SLOT_PREFIX "%u",binding.slot);
        int token=-1;
        if (notify_register_check(name,&token)!=NOTIFY_STATUS_OK) return;
        binding.token=token; binding.owner=view; binding.material=material; binding.backdrop=layer;
        binding.originalFilters=layer.filters; binding.originalConfiguration=GFCopyConfiguration(layer);
        objc_setAssociatedObject(view,&GFBindingKey,binding,OBJC_ASSOCIATION_RETAIN_NONATOMIC);
        GFSetWeakBinding(material,&GFMaterialBindingKey,binding);
        GFSetWeakBinding(layer,&GFLayerBindingKey,binding);
    }
    BOOL dark=view.traitCollection.userInterfaceStyle==UIUserInterfaceStyleDark;
    uint64_t packed=GFFolderPackGeometryState(width,height,radius,view.window.screen.scale,dark,false);
    if (!packed) { GFDefer(view,binding); return; }
    if (packed!=binding.packed) {
        if (notify_set_state(binding.token,packed)!=NOTIFY_STATUS_OK) { GFDefer(view,binding); return; }
        binding.packed=packed; binding.variant=!binding.variant;
        char name[128]; snprintf(name,sizeof(name),GF_FOLDER_STATE_SLOT_PREFIX "%u",binding.slot);
        notify_post(name);
    }
    NSString *name=[NSString stringWithFormat:@GF_FOLDER_FILTER_PREFIX "%u.%s.v%u",binding.slot,
                    dark?"dark":"light",binding.variant?1:0];
    if (GFApply(binding,name,ready==GF_FOLDER_READY_PROBE_FALLBACK)) GFCancelRetry(GFLifecycle(view));
    else GFDefer(view,binding);
}
static void GFTickAll(void) {
    for (UIView *view in GFSeen().allObjects) GFRefresh(view);
}

// Each class gets an owned method entry before method_setImplementation. An
// inherited UIView IMP is copied, never replaced on UIView or a superclass.
typedef struct {
    __unsafe_unretained Class cls;
    IMP layout;
    IMP window;
    IMP traits;
    BOOL installed;
} GFHooks;
static GFHooks GFSmall, GFLarge, GFMaterialHooks;
static void GFNativeCallback(UIView *s,SEL c,IMP original,UITraitCollection *previous,BOOL trait,BOOL material) {
    GFFolderBinding *binding=material?GFAssociatedBinding(s,&GFMaterialBindingKey):nil;
    UIView *owner=material?binding.owner:s;
    GFFolderLifecycle *state=owner?GFLifecycle(owner):nil;
    if (state) ++state.nativeDepth;
    @try {
        if (trait) ((void(*)(id,SEL,id))original)(s,c,previous);
        else ((void(*)(id,SEL))original)(s,c);
    } @finally { if (state) --state.nativeDepth; }
    if (owner) GFRefresh(owner);
}
static void GFSmallLayout(UIView *s,SEL c) { GFNativeCallback(s,c,GFSmall.layout,nil,NO,NO); }
static void GFLargeLayout(UIView *s,SEL c) { GFNativeCallback(s,c,GFLarge.layout,nil,NO,NO); }
static void GFSmallWindow(UIView *s,SEL c) { GFNativeCallback(s,c,GFSmall.window,nil,NO,NO); }
static void GFLargeWindow(UIView *s,SEL c) { GFNativeCallback(s,c,GFLarge.window,nil,NO,NO); }
static void GFSmallTraits(UIView *s,SEL c,UITraitCollection *p) { GFNativeCallback(s,c,GFSmall.traits,p,YES,NO); }
static void GFLargeTraits(UIView *s,SEL c,UITraitCollection *p) { GFNativeCallback(s,c,GFLarge.traits,p,YES,NO); }
static void GFMaterialLayout(UIView *s,SEL c) { GFNativeCallback(s,c,GFMaterialHooks.layout,nil,NO,YES); }
static void GFMaterialWindow(UIView *s,SEL c) { GFNativeCallback(s,c,GFMaterialHooks.window,nil,NO,YES); }
static void GFMaterialTraits(UIView *s,SEL c,UITraitCollection *p) { GFNativeCallback(s,c,GFMaterialHooks.traits,p,YES,YES); }
static BOOL GFSignature(Method method, unsigned count) {
    if (!method || method_getNumberOfArguments(method) != count) return NO;
    char type[32]; method_getReturnType(method,type,sizeof(type));
    if (strcmp(type,"v")) return NO;
    if (count == 3) { method_getArgumentType(method,2,type,sizeof(type)); if (type[0] != '@') return NO; }
    return YES;
}
static void GFInstall(GFHooks *h,NSString *name,IMP layout,IMP window,IMP traits) {
    if (h->installed) return;
    Class cls = NSClassFromString(name);
    if (!cls || cls == UIView.class || ![cls isSubclassOfClass:UIView.class]) return;
    SEL selectors[] = {@selector(layoutSubviews),@selector(didMoveToWindow),@selector(traitCollectionDidChange:)};
    IMP replacements[] = {layout,window,traits};
    IMP *originals[] = {&h->layout,&h->window,&h->traits};
    Method methods[3];
    for (unsigned i=0;i<3;++i) {
        methods[i] = class_getInstanceMethod(cls,selectors[i]);
        if (!GFSignature(methods[i],i == 2 ? 3 : 2)) return;
    }
    h->cls = cls;
    h->installed = YES;
    for (unsigned i=0;i<3;++i) {
        Method inherited = methods[i];
        class_addMethod(cls,selectors[i],method_getImplementation(inherited),method_getTypeEncoding(inherited));
        // The local ownership check makes parent-IMP mutation impossible even if
        // a future runtime refuses class_addMethod for an inherited selector.
        unsigned count=0; Method *owned=class_copyMethodList(cls,&count); Method local=NULL;
        for (unsigned j=0;j<count;++j) if (method_getName(owned[j]) == selectors[i]) local=owned[j];
        free(owned);
        if (!local) continue;
        *originals[i] = method_setImplementation(local,replacements[i]);
    }
}
static void GFScan(UIView *v, NSUInteger *budget) {
    if (!v || !*budget) return;
    --*budget;
    if ((GFSmall.cls && [v isKindOfClass:GFSmall.cls]) || (GFLarge.cls && [v isKindOfClass:GFLarge.cls])) GFRefresh(v);
    for (UIView *child in v.subviews.copy) GFScan(child,budget);
}
static void GFChanged(CFNotificationCenterRef c,void *o,CFStringRef n,const void *obj,CFDictionaryRef info) {
    (void)c;(void)o;(void)n;(void)obj;(void)info;
    dispatch_async(dispatch_get_main_queue(),^{ GFPreferencesLoaded = NO; GFTickAll(); });
}
__attribute__((constructor)) static void GFInitialize(void) {
    if (![NSBundle.mainBundle.bundleIdentifier isEqualToString:@"com.apple.springboard"]) return;
    static dispatch_once_t once;
    dispatch_once(&once,^{
        dispatch_async(dispatch_get_main_queue(),^{
            GFInstallLayerHook();
            GFInstall(&GFMaterialHooks,@"MTMaterialView",(IMP)GFMaterialLayout,(IMP)GFMaterialWindow,(IMP)GFMaterialTraits);
            GFInstall(&GFSmall,@"SBFolderIconImageView",(IMP)GFSmallLayout,(IMP)GFSmallWindow,(IMP)GFSmallTraits);
            GFInstall(&GFLarge,@"SBFolderBackgroundView",(IMP)GFLargeLayout,(IMP)GFLargeWindow,(IMP)GFLargeTraits);
            CFNotificationCenterRef center = CFNotificationCenterGetDarwinNotifyCenter();
            CFNotificationCenterAddObserver(center,NULL,GFChanged,CFSTR(GF_FOLDER_PREFS_CHANGED_NOTIFY),NULL,CFNotificationSuspensionBehaviorDeliverImmediately);
            CFNotificationCenterAddObserver(center,NULL,GFChanged,CFSTR(GF_FOLDER_BACKBOARD_READY_NOTIFY),NULL,CFNotificationSuspensionBehaviorDeliverImmediately);
            CFNotificationCenterAddObserver(center,NULL,GFChanged,CFSTR(GF_FOLDER_BACKBOARD_SAFEMODE_NOTIFY),NULL,CFNotificationSuspensionBehaviorDeliverImmediately);
            NSUInteger budget=12000;
            for (UIScene *scene in UIApplication.sharedApplication.connectedScenes) {
                if (![scene isKindOfClass:UIWindowScene.class]) continue;
                for (UIWindow *window in ((UIWindowScene *)scene).windows.copy) GFScan(window,&budget);
            }
        });
    });
}
