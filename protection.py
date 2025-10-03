# protection.py
import os
from datetime import datetime
from flask import render_template

class ProjectProtection:
    def __init__(self):
        self.expiry_date = datetime(2024, 12, 31)  # Set your expiry
        self.required_files = ['.env', 'license.key']
        
    def is_valid(self):
        # Check expiry
        if datetime.now() > self.expiry_date:
            return False, "Project license has expired"
            
        # Check required files
        for file in self.required_files:
            if not os.path.exists(file):
                return False, f"Required file missing: {file}"
                
        return True, "Valid"
    
    def protection_middleware(self):
        valid, message = self.is_valid()
        if not valid:
            return render_template('protection_error.html', 
                                message=message), 403
        return None

# Initialize protection
project_protection = ProjectProtection()

# In app.py, add this:
@app.before_request
def check_protection():
    return project_protection.protection_middleware()