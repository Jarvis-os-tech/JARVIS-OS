#----------------------------------------------------------------
# Generated CMake target import file.
#----------------------------------------------------------------

# Commands may need to know the format version.
set(CMAKE_IMPORT_FILE_VERSION 1)

# Import target "KF6::IdleTime" for configuration ""
set_property(TARGET KF6::IdleTime APPEND PROPERTY IMPORTED_CONFIGURATIONS NOCONFIG)
set_target_properties(KF6::IdleTime PROPERTIES
  IMPORTED_LINK_DEPENDENT_LIBRARIES_NOCONFIG "Qt6::Gui"
  IMPORTED_LOCATION_NOCONFIG "${_IMPORT_PREFIX}/lib/libKF6IdleTime.so.6.32.0"
  IMPORTED_SONAME_NOCONFIG "libKF6IdleTime.so.6"
  )

list(APPEND _cmake_import_check_targets KF6::IdleTime )
list(APPEND _cmake_import_check_files_for_KF6::IdleTime "${_IMPORT_PREFIX}/lib/libKF6IdleTime.so.6.32.0" )

# Commands beyond this point should not need to know the version.
set(CMAKE_IMPORT_FILE_VERSION)
