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
static char GFBindingKey;
@class GFFolderBinding;
static void GFRefresh(UIView *view);
static void GFRestore(GFFolderBinding *binding);
static void GFTickAll(void);
static uint64_t GFReadyState(void);
static BOOL GFEnabled(void);
static NSHashTable<UIView *> *GFSeen(void);

@interface GFFolderBackdropView : UIView
@property(nonatomic,copy) NSString *filterName;
- (BOOL)attach:(NSString *)name probe:(BOOL)probe;
@end
@implementation GFFolderBackdropView
+ (Class)layerClass { return NSClassFromString(@"CABackdropLayer") ?: CALayer.class; }
- (instancetype)initWithFrame:(CGRect)frame {
    if ((self = [super initWithFrame:frame])) {
        self.userInteractionEnabled = NO;
        self.isAccessibilityElement = NO;
        self.opaque = NO;
        self.backgroundColor = UIColor.clearColor;
        self.accessibilityIdentifier = @"GFFolderGlass";
    }
    return self;
}
- (BOOL)attach:(NSString *)name probe:(BOOL)probe {
    Class backdrop = NSClassFromString(@"CABackdropLayer");
    if (!backdrop || ![self.layer isKindOfClass:backdrop]) return NO;
    if ([_filterName isEqualToString:name] && self.layer.filters.count == 1) return YES;
    @try {
        [self.layer setValue:@NO forKey:@"layerUsesCoreImageFilters"];
        [self.layer setValue:@NO forKey:@"windowServerAware"];
        // Unique grouping prevents backdrop coalescing across folder instances.
        [self.layer setValue:[NSString stringWithFormat:@"com.ning.glassfolder.p%d.%@",getpid(),name] forKey:@"groupName"];
        [self.layer setValue:@"com.ning.glassfolder.glass" forKey:@"groupNamespace"];
        [self.layer setValue:@NO forKey:@"ignoresScreenClip"];
        [self.layer setValue:@1 forKey:@"scale"];
        [self.layer setValue:@YES forKey:@"enabled"];
        Class filterClass = NSClassFromString(@"CAFilter");
        SEL selector = NSSelectorFromString(@"filterWithType:");
        if (![filterClass respondsToSelector:selector]) return NO;
        id filter = ((id(*)(id,SEL,id))objc_msgSend)(filterClass,selector,name);
        if (!filter) return NO;
        if (probe) [filter setValue:@0.01 forKey:@"inputRadius"];
        self.layer.filters = @[filter];
        self.filterName = name;
        return YES;
    } @catch (__unused NSException *exception) { return NO; }
}
@end

@interface GFFolderBinding : NSObject
@property(nonatomic) uint32_t slot;
@property(nonatomic) int token;
@property(nonatomic) uint64_t packed;
@property(nonatomic) BOOL variant;
@property(nonatomic) BOOL active;
@property(nonatomic) BOOL originalHidden;
@property(nonatomic,weak) UIView *owner;
@property(nonatomic,weak) UIView *material;
@property(nonatomic,strong) GFFolderBackdropView *glass;
@end
@implementation GFFolderBinding
- (void)dealloc {
    int token = _token; uint32_t slot = _slot;
    GFFolderBackdropView *glass = _glass;
    UIView *material = _material;
    BOOL restore = _active, hidden = _originalHidden;
    void (^cleanup)(void) = ^{
        [CATransaction begin];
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
        if (restore && material) material.hidden = hidden;
        glass.layer.filters = nil;
        [glass removeFromSuperview];
        [CATransaction commit];
    };
    if ([NSThread isMainThread]) cleanup();
    else dispatch_async(dispatch_get_main_queue(),cleanup);
}
@end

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
static BOOL GFVisible(UIView *view) {
    if (!view.window) return NO;
    for (UIView *p = view; p; p = p.superview) if (p.hidden || p.alpha <= 0.001) return NO;
    CGRect r = [view convertRect:view.bounds toView:view.window];
    return CGRectIntersectsRect(r, view.window.bounds);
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
static void GFRestore(GFFolderBinding *binding) {
    if (!binding) return;
    if (binding.active && binding.material) binding.material.hidden = binding.originalHidden;
    binding.active = NO;
    [binding.glass removeFromSuperview];
    binding.glass.layer.filters = nil;
    binding.glass.filterName = nil;
    if (binding.packed && binding.token >= 0) {
        notify_set_state(binding.token,0);
        char name[128];
        snprintf(name,sizeof(name),GF_FOLDER_STATE_SLOT_PREFIX "%u",binding.slot);
        notify_post(name);
    }
    binding.packed = 0;
    UIView *owner = binding.owner;
    if (owner && objc_getAssociatedObject(owner,&GFBindingKey) == binding)
        objc_setAssociatedObject(owner,&GFBindingKey,nil,OBJC_ASSOCIATION_RETAIN_NONATOMIC);
}
static void GFRefresh(UIView *view) {
    if (![NSThread isMainThread]) return;
    [GFSeen() addObject:view];
    GFFolderBinding *binding = objc_getAssociatedObject(view,&GFBindingKey);
    uint64_t ready = GFReadyState();
    if (!GFEnabled() || (ready != GF_FOLDER_READY_IDENTITY_HOOKED &&
        ready != GF_FOLDER_READY_PROBE_FALLBACK) || !GFVisible(view)) { GFRestore(binding); return; }
    UIView *material = GFMaterial(view);
    if (!material || CGRectIsEmpty(material.bounds) || material.layer.mask ||
        !CATransform3DIsAffine(material.layer.transform) || material.layer.speed != 1 ||
        material.layer.timeOffset != 0 || material.layer.beginTime != 0) { GFRestore(binding); return; }
    for (NSString *key in material.layer.animationKeys) {
        CAAnimation *animation = [material.layer animationForKey:key];
        // Both siblings share a time base. An unanchored beginTime would restart
        // when reattached, so retain stock until a later lifecycle refresh.
        if (![animation isKindOfClass:CAPropertyAnimation.class] || animation.beginTime <= 0) {
            GFRestore(binding); return;
        }
        NSString *path = ((CAPropertyAnimation *)animation).keyPath;
        NSSet *allowed = [NSSet setWithObjects:@"bounds",@"position",@"transform",@"cornerRadius",@"opacity",nil];
        if (![allowed containsObject:path]) { GFRestore(binding); return; }
    }
    CGFloat radius = GFNativeRadius(view,material);
    // No guessed private radius getter or rectangle-shaped replacement: fail closed.
    if (!isfinite(radius) || radius <= 0) { GFRestore(binding); return; }
    if (binding && binding.material != material) { GFRestore(binding); binding = nil; }
    if (!binding) {
        int slot = GFFolderAcquireSlot(GFUsedSlots, GF_FOLDER_MAX_SLOTS);
        if (slot < 0) return; // concurrent capacity only, not process-lifetime quota
        binding = [GFFolderBinding new];
        binding.slot = (uint32_t)slot;
        binding.token = -1;
        char name[128];
        snprintf(name,sizeof(name),GF_FOLDER_STATE_SLOT_PREFIX "%u",binding.slot);
        int token = -1;
        if (notify_register_check(name,&token) != NOTIFY_STATUS_OK) return;
        binding.token = token;
        binding.glass = [[GFFolderBackdropView alloc] initWithFrame:CGRectZero];
        binding.owner = view;
        objc_setAssociatedObject(view,&GFBindingKey,binding,OBJC_ASSOCIATION_RETAIN_NONATOMIC);
        [GFSeen() addObject:view];
    }
    if (!binding.active) { binding.material = material; binding.originalHidden = material.hidden; }
    if (binding.originalHidden) { GFRestore(binding); return; }
    BOOL dark = view.traitCollection.userInterfaceStyle == UIUserInterfaceStyleDark;
    uint64_t packed = GFFolderPackGeometryState(material.bounds.size.width,material.bounds.size.height,
                                                radius,view.window.screen.scale,dark,false);
    if (!packed) { GFRestore(binding); return; }
    if (packed != binding.packed) {
        if (notify_set_state(binding.token,packed) != NOTIFY_STATUS_OK) { GFRestore(binding); return; }
        binding.packed = packed;
        char slotName[128];
        snprintf(slotName,sizeof(slotName),GF_FOLDER_STATE_SLOT_PREFIX "%u",binding.slot);
        notify_post(slotName);
        binding.variant = !binding.variant;
    }
    NSString *filter = [NSString stringWithFormat:@GF_FOLDER_FILTER_PREFIX "%u.%s.v%u",
                        binding.slot,dark ? "dark" : "light",binding.variant ? 1 : 0];
    GFFolderBackdropView *glass = binding.glass;
    [CATransaction begin];
    [CATransaction setDisableActions:YES];
    glass.bounds = material.bounds;
    glass.center = material.center;
    glass.transform = material.transform;
    glass.alpha = material.alpha;
    glass.layer.cornerRadius = radius;
    glass.layer.cornerCurve = material.layer.cornerCurve;
    glass.clipsToBounds = YES;
    if (![glass attach:filter probe:ready == GF_FOLDER_READY_PROBE_FALLBACK]) {
        [CATransaction commit]; GFRestore(binding); return;
    }
    NSUInteger index = [view.subviews indexOfObjectIdenticalTo:material];
    if (glass.superview != view || [view.subviews indexOfObjectIdenticalTo:glass]+1 != index)
        [view insertSubview:glass belowSubview:material];
    // Preserve standard geometry AND opacity animations, including timing.
    // Drop stale keys; refresh copies because UIKit may reuse an animation key.
    [glass.layer removeAllAnimations];
    for (NSString *key in material.layer.animationKeys) {
        CAAnimation *anim = [[material.layer animationForKey:key] copy];
        if (!anim) continue;
        // A visual mirror must never call the system transition's delegate.
        anim.delegate = nil;
        [glass.layer addAnimation:anim forKey:key];
    }
    binding.active = YES;
    material.hidden = YES;
    [CATransaction commit];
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
static GFHooks GFSmall, GFLarge;
static void GFSmallLayout(UIView *s,SEL c) { ((void(*)(id,SEL))GFSmall.layout)(s,c); GFRefresh(s); }
static void GFLargeLayout(UIView *s,SEL c) { ((void(*)(id,SEL))GFLarge.layout)(s,c); GFRefresh(s); }
static void GFSmallWindow(UIView *s,SEL c) { ((void(*)(id,SEL))GFSmall.window)(s,c); GFRefresh(s); }
static void GFLargeWindow(UIView *s,SEL c) { ((void(*)(id,SEL))GFLarge.window)(s,c); GFRefresh(s); }
static void GFSmallTraits(UIView *s,SEL c,UITraitCollection *p) { ((void(*)(id,SEL,id))GFSmall.traits)(s,c,p); GFRefresh(s); }
static void GFLargeTraits(UIView *s,SEL c,UITraitCollection *p) { ((void(*)(id,SEL,id))GFLarge.traits)(s,c,p); GFRefresh(s); }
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
