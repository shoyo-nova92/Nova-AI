#pragma once
#include <atomic>

// Signal-only cross-thread control. Session state is modified solely by the
// execution thread after a model call or an already-dispatched action settles.
namespace RuntimeControl {
enum class PauseSource { UNKNOWN, VOICE, HOTKEY, PROVIDER_CANCELLATION };
inline std::atomic<bool> pauseRequested{false};
inline std::atomic<PauseSource> requestedBy{PauseSource::UNKNOWN};
inline std::atomic<unsigned> activeCalls{0};
inline void requestPause(PauseSource source=PauseSource::UNKNOWN){requestedBy.store(source,std::memory_order_release);pauseRequested.store(true,std::memory_order_release);}
inline bool isPauseRequested(){return pauseRequested.load(std::memory_order_acquire);}
inline void clearPause(){pauseRequested.store(false,std::memory_order_release);requestedBy.store(PauseSource::UNKNOWN,std::memory_order_release);}
inline const char* pauseSourceName(){switch(requestedBy.load(std::memory_order_acquire)){case PauseSource::VOICE:return "voice";case PauseSource::HOTKEY:return "hotkey";case PauseSource::PROVIDER_CANCELLATION:return "provider_cancellation";default:return "unknown";}}
inline bool active(){return activeCalls.load(std::memory_order_acquire)>0;}
struct Activity {
    Activity(){activeCalls.fetch_add(1,std::memory_order_acq_rel);}
    ~Activity(){activeCalls.fetch_sub(1,std::memory_order_acq_rel);}
    Activity(const Activity&)=delete;
    Activity& operator=(const Activity&)=delete;
};
}
